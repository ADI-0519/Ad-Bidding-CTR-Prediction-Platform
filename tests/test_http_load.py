"""Shared-fixture and actual JavaScript semantic checks; not load evidence."""

import importlib.util
import json
import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ctr_platform.artifacts import canonical_json, file_sha256
from ctr_platform.training import TrainingConfig, train
from tests.support import fixture_splits

ROOT = Path(__file__).resolve().parents[1]
PREPARE_PATH = ROOT / "scripts/prepare-http-load.py"
SCRIPT_PATH = ROOT / "scripts/http-load.js"
_spec = importlib.util.spec_from_file_location("http_load_prepare", PREPARE_PATH)
prepare_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(prepare_module)


class HttpFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.bundle = cls.root / "bundle"
        cls.splits = fixture_splits()
        train(
            cls.splits,
            {},
            cls.bundle,
            TrainingConfig(n_features=128, max_rounds=8, early_stopping_rounds=2),
        )
        cls.data = cls.root / "data.jsonl"
        records = [record for split in cls.splits.values() for record in split]
        cls.data.write_bytes(
            b"".join(
                canonical_json(
                    {
                        "event_id": record.event_id,
                        "event_time": record.event_time.isoformat().replace("+00:00", "Z"),
                        "label": record.label,
                        "features": record.features,
                    }
                )
                + b"\n"
                for record in records
            )
        )

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_fixture_uses_shared_model_outputs_without_labels_and_refuses_overwrite(self):
        with TemporaryDirectory() as temp:
            output = Path(temp) / "run"
            path = prepare_module.prepare(
                self.data, self.bundle, output, rows=4, rate=5, warmup_seconds=1, measure_seconds=2
            )
            plan = json.loads(path.read_text())
            fixture = json.loads(Path(plan["fixture_path"]).read_text())
            self.assertEqual(4, len(fixture))
            self.assertNotIn("label", fixture[0])
            self.assertEqual(100, plan["deadline_ms"])
            self.assertEqual(file_sha256(self.data), plan["source_sha256"])
            self.assertEqual(file_sha256(SCRIPT_PATH), plan["script_sha256"])
            self.assertEqual(file_sha256(Path(plan["fixture_path"])), plan["fixture_sha256"])
            bundle = prepare_module.load_bundle(self.bundle)
            expected = bundle.predict([row["features"] for row in fixture])
            for row, probability in zip(fixture, expected, strict=True):
                self.assertAlmostEqual(row["expected_probability"], probability, places=7)
                self.assertEqual(set(row["expected_bid"]), {"bid_cpm_micros", "reason", "currency"})
            with self.assertRaises(FileExistsError):
                prepare_module.prepare(self.data, self.bundle, output, rows=4)

    def test_invalid_limits_and_insufficient_fixture_do_not_create_successful_plan(self):
        for index, kwargs in enumerate(
            (
                {"rows": 0},
                {"rate": True},
                {"measure_seconds": 0},
                {"preallocated_vus": 20, "max_vus": 10},
                {"endpoint": "/other"},
                {"rows": 999999},
            )
        ):
            with self.subTest(kwargs=kwargs), TemporaryDirectory() as temp:
                output = Path(temp) / str(index)
                with self.assertRaises((TypeError, ValueError)):
                    prepare_module.prepare(self.data, self.bundle, output, **kwargs)
                self.assertFalse((output / "run-plan.json").exists())


@unittest.skipUnless(shutil.which("node"), "Node is required for k6-script semantic unit checks")
class HttpJavaScriptTests(unittest.TestCase):
    def evaluate(self, expression):
        runner = r"""
const fs = require('fs'), vm = require('vm'), crypto = require('crypto');
const scriptPath = process.argv[1], expression = process.argv[2];
const script = fs.readFileSync(scriptPath, 'utf8');
const hash = value => crypto.createHash('sha256').update(value).digest('hex');
const fixture = JSON.stringify([{features:{x:1},expected_probability:0.2,
 expected_bid:{bid_cpm_micros:200,reason:'bid',currency:'USD'}}]);
const plan = {format_version:1,run_id:'test',base_url:'http://127.0.0.1:8000',endpoint:'/predict',
 rate:2,warmup_seconds:1,measure_seconds:2,grace_seconds:1,deadline_ms:100,request_timeout_ms:100,
 preallocated_vus:8,max_vus:16,bundle_id:'bundle',fixture_path:'fixture',fixture_rows:1,
 fixture_sha256:hash(fixture),source_sha256:'source',script_path:scriptPath,script_sha256:hash(script),
 bid_policy:{value_per_click_micros:1,max_bid_cpm_micros:1000,floor_cpm_micros:0,currency:'USD'}};
const files = {plan:JSON.stringify(plan),fixture,[scriptPath]:script};
const context = vm.createContext({__ENV:{HTTP_PLAN:'plan',HTTP_SUMMARY:'summary'},open:path=>{
 if (!(path in files)) throw Error('absent'); return files[path];},console});
const module = new vm.SourceTextModule(script,{context});
const fake = exports => new vm.SyntheticModule(Object.keys(exports),function(){
 for(const [key,value] of Object.entries(exports)) this.setExport(key,value);},{context});
const execution = {scenario:{name:'measure',iterationInTest:0,progress:0},instance:{currentTestRunDuration:0}};
const state = {calls:[],posts:0,elapsed:10,interruptMetric:null,execution};
context.testState = state;
const metrics = class {constructor(name){this.name=name;} add(value){
 if(state.interruptMetric===this.name) throw Error('injected iteration interruption');
 state.calls.push({name:this.name,value});}};
const modules = {'k6/http':fake({default:{post(url,payload){
 state.posts++;
 execution.instance.currentTestRunDuration=state.elapsed;
 return {status:200,json(){return {request_id:JSON.parse(payload).request_id,bundle_id:'bundle',
  prediction_count:1,probabilities:[0.2]};}};}}}),
 'k6/execution':fake({default:execution}), 'k6/metrics':fake({Counter:metrics,Trend:metrics}),
 'k6/data':fake({SharedArray:class {constructor(name,build){return build()}}}),
 'k6/crypto':fake({default:{sha256:hash}})};
(async()=>{await module.link(name=>modules[name]);await module.evaluate();
 const test = new vm.Script('('+expression+')(api)',{});
 context.api=module.namespace; console.log(JSON.stringify(test.runInContext(context)));})()
 .catch(error=>{console.error(error);process.exit(1)});
"""
        result = subprocess.run(
            [
                shutil.which("node"),
                "--experimental-vm-modules",
                "-e",
                runner,
                str(SCRIPT_PATH),
                expression,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, result.returncode, result.stderr)
        return json.loads(result.stdout)

    def test_each_response_requires_its_own_identity_bundle_probability_and_count(self):
        result = self.evaluate("""api => {
 const fixture={expected_probability:0.2,expected_bid:{bid_cpm_micros:200,reason:'bid',currency:'USD'}};
 const good={request_id:'mine',bundle_id:'bundle',probabilities:[0.2],prediction_count:1};
 const values=[good,{...good,request_id:'other'},{...good,bundle_id:'wrong'},
 {...good,probabilities:[0.5]},{...good,probabilities:[NaN]},
 {...good,probabilities:[0.2,0.2]},{...good,prediction_count:2}];
 return values.map(body=>api.validateResponse(body,'mine',fixture,'/predict','bundle'));
}""")
        self.assertEqual([True, False, False, False, False, False, False], result)

    def test_bid_no_bid_is_valid_but_wrong_policy_result_is_not(self):
        result = self.evaluate("""api => {
 const fixture={expected_probability:0.2,expected_bid:{bid_cpm_micros:0,reason:'below_floor',currency:'USD'}};
 const good={request_id:'mine',bundle_id:'bundle',ctr:0.2,prediction_count:1,
 bid_cpm_micros:0,reason:'below_floor',currency:'USD'};
 return [good,{...good,bid_cpm_micros:1},{...good,currency:'GBP'},{...good,reason:'bid'}]
 .map(body=>api.validateResponse(body,'mine',fixture,'/bid','bundle'));
}""")
        self.assertEqual([True, False, False, False], result)

    def test_drops_and_unfinished_work_remain_in_all_intended_denominator(self):
        result = self.evaluate("""api => {
 const metric=count=>({values:{count}});
 const data={metrics:{http_started:metric(3),http_completed:metric(3),
 http_semantic_valid:metric(3),http_useful_timely:metric(3),
 'dropped_iterations{scenario:measure}':metric(1),http_client_ms:{values:{'p(99)':10}}}};
 const complete=api.summarizeMetrics(data,{rate:2,measure_seconds:2,deadline_ms:100});
 data.metrics.http_completed=metric(2);
 const interrupted=api.summarizeMetrics(data,{rate:2,measure_seconds:2,deadline_ms:100});
 return [complete,interrupted];
}""")
        self.assertEqual(4, result[0]["counts"]["intended"])
        self.assertEqual(1, result[0]["counts"]["dropped"])
        self.assertEqual(0.75, result[0]["useful_timely_fraction_of_intended"])
        self.assertFalse(result[0]["slo_pass"])
        self.assertFalse(result[0]["capacity_claim_eligible"])
        self.assertFalse(result[1]["audit_complete"])

    def test_warmup_is_separate_and_full_client_p99_controls_slo(self):
        result = self.evaluate("""api => {
 const metric=count=>({values:{count}});
 const data={metrics:{http_started:metric(4),http_completed:metric(4),
 http_semantic_valid:metric(4),http_useful_timely:metric(4),
 http_client_ms:{values:{'p(99)':101}},http_req_duration:{values:{'p(99)':1}}}};
 const summary=api.summarizeMetrics(data,{rate:2,measure_seconds:2,deadline_ms:100});
 return {summary,scenarios:api.options.scenarios};
}""")
        self.assertFalse(result["summary"]["slo_pass"])
        self.assertEqual("measure", result["scenarios"]["measure"]["exec"])
        self.assertEqual("warmup", result["scenarios"]["warmup"]["exec"])
        self.assertEqual("2s", result["scenarios"]["measure"]["startTime"])

    def test_completion_marker_is_last_and_invalid_clocks_invalidate_the_audit(self):
        result = self.evaluate("""api => {
 api.measure();
 const finished=testState.calls.map(row=>row.name);
 testState.calls.length=0;testState.execution.instance.currentTestRunDuration=0;
 testState.interruptMetric='http_late';
 try{api.measure();}catch(error){}
 const interrupted=testState.calls.map(row=>row.name);
 testState.calls.length=0;testState.execution.instance.currentTestRunDuration=0;
 testState.interruptMetric=null;testState.elapsed=-1;api.measure();
 const metrics={};for(const row of testState.calls){
  if(!metrics[row.name])metrics[row.name]={values:{count:0}};
  metrics[row.name].values.count+=row.value;
 }
 const summary=api.summarizeMetrics({metrics},{rate:1,measure_seconds:1,deadline_ms:100});
 return {finished,interrupted,summary};
}""")
        self.assertEqual("http_completed", result["finished"][-1])
        self.assertNotIn("http_completed", result["interrupted"])
        self.assertEqual(1, result["summary"]["counts"]["clock_errors"])
        self.assertFalse(result["summary"]["audit_complete"])
        self.assertFalse(result["summary"]["capacity_claim_eligible"])
        self.assertTrue(result["summary"]["audit_errors"])

    def test_half_open_source_window_and_slot_cap_suppress_extra_posts(self):
        result = self.evaluate("""api => {
 testState.execution.scenario.progress=1;api.measure();
 testState.execution.scenario.progress=0.5;testState.execution.scenario.iterationInTest=4;api.measure();
 testState.execution.scenario.progress=0.99;testState.execution.scenario.iterationInTest=3;api.measure();
 testState.execution.scenario.name='warmup';testState.execution.scenario.iterationInTest=2;
 testState.execution.instance.currentTestRunDuration=0;api.warmup();
 const counts={};for(const row of testState.calls)counts[row.name]=(counts[row.name]||0)+row.value;
 return {posts:testState.posts,counts,thresholds:api.options.thresholds};
}""")
        self.assertEqual(1, result["posts"])
        self.assertEqual(1, result["counts"]["http_started"])
        self.assertEqual(1, result["counts"]["http_completed"])
        self.assertEqual(1, result["counts"]["http_useful_timely"])
        self.assertEqual(2, result["counts"]["http_extra_scheduler_invocations"])
        self.assertEqual(1, result["counts"]["http_suppressed_late"])
        self.assertEqual(1, result["counts"]["http_suppressed_overcap"])
        self.assertEqual(1, result["counts"]["http_warmup_suppressed"])
        self.assertEqual(["count==4"], result["thresholds"]["http_started"])
        self.assertEqual(["count==4"], result["thresholds"]["http_completed"])


if __name__ == "__main__":
    unittest.main()
