"""One versioned, label-free sparse representation for training and serving."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from math import copysign, isfinite, log1p
from types import MappingProxyType
from typing import Literal

import numpy as np
from scipy.sparse import csr_matrix
from sklearn.feature_extraction import FeatureHasher

from ctr_platform.data import validate_feature_names

type FeatureValue = str | int | float | None
type FeatureRow = Mapping[str, FeatureValue]
type FeatureKind = Literal["numeric", "categorical"]


@dataclass(frozen=True)
class FeatureEncoder:
    schema: Mapping[str, FeatureKind]
    n_features: int = 65_536

    def __post_init__(self) -> None:
        validate_feature_names(self.schema)
        if isinstance(self.n_features, bool) or not isinstance(self.n_features, int):
            raise TypeError("n_features must be an integer")
        if not 16 <= self.n_features <= 2**24:
            raise ValueError("n_features must be between 16 and 2**24")
        if not self.schema or any(
            not isinstance(name, str) or not name.strip() or kind not in ("numeric", "categorical")
            for name, kind in self.schema.items()
        ):
            raise ValueError("a nonempty numeric/categorical feature schema is required")
        object.__setattr__(self, "schema", MappingProxyType(dict(self.schema)))

    @classmethod
    def fit(cls, rows: Sequence[FeatureRow], *, n_features: int = 65_536) -> "FeatureEncoder":
        if not rows:
            raise ValueError("cannot infer features from empty fit data")
        schema: dict[str, FeatureKind] = {}
        names = sorted({name for row in rows for name in row})
        for name in names:
            kinds = set()
            for row in rows:
                value = row.get(name)
                if value is not None:
                    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                        raise TypeError(f"unsupported value for feature {name!r}")
                    kinds.add("categorical" if isinstance(value, str) else "numeric")
            if len(kinds) > 1:
                raise ValueError(f"mixed numeric/categorical values for feature {name!r}")
            if not kinds:
                raise ValueError(
                    f"cannot infer type of all-null fit feature {name!r}; declare a schema"
                )
            schema[name] = "numeric" if "numeric" in kinds else "categorical"
        encoder = cls(schema, n_features)
        # Schema fitting must validate values, not allocate and discard a full
        # hashed matrix that the training caller immediately constructs again.
        for row in rows:
            encoder.validate_row(row)
        return encoder

    def _validated_values(self, row: FeatureRow):
        if not isinstance(row, Mapping):
            raise TypeError("a feature row must be a mapping")
        unknown = set(row) - self.schema.keys()
        if unknown:
            raise ValueError(f"unknown features: {sorted(map(str, unknown))}")
        for name, kind in self.schema.items():
            value = row.get(name)
            if value is not None:
                if kind == "categorical":
                    if not isinstance(value, str):
                        raise TypeError(f"feature {name!r} requires a string or null")
                else:
                    if isinstance(value, bool) or not isinstance(value, (int, float)):
                        raise TypeError(f"feature {name!r} requires a number or null")
                    value = float(value)
                    if not isfinite(value):
                        raise ValueError(f"feature {name!r} must be finite")
            yield name, kind, value

    def validate_row(self, row: FeatureRow) -> None:
        """Check a single job without hashing/scoring; isolate poison records."""
        for _ in self._validated_values(row):
            pass

    def transform(self, rows: Sequence[FeatureRow]) -> csr_matrix:
        if not rows:
            raise ValueError("at least one feature row is required")
        tokens = []
        for row in rows:
            encoded = {}
            for name, kind, value in self._validated_values(row):
                if value is None:
                    encoded[json.dumps([name, "missing"], separators=(",", ":"))] = 1.0
                elif kind == "categorical":
                    encoded[json.dumps([name, "category", value], separators=(",", ":"))] = 1.0
                else:
                    encoded[json.dumps([name, "present"], separators=(",", ":"))] = 1.0
                    encoded[json.dumps([name, "number"], separators=(",", ":"))] = copysign(
                        log1p(abs(value)), value
                    )
            tokens.append(encoded)
        return (
            FeatureHasher(
                n_features=self.n_features,
                input_type="dict",
                alternate_sign=False,
                dtype=np.float32,
            )
            .transform(tokens)
            .tocsr()
        )

    def to_dict(self) -> dict:
        return {
            "version": 1,
            "algorithm": "sklearn-featurehasher-murmurhash3-32",
            "alternate_sign": False,
            "numeric_transform": "signed_log1p",
            "n_features": self.n_features,
            "schema": dict(self.schema),
        }

    @classmethod
    def from_dict(cls, payload: dict) -> "FeatureEncoder":
        expected = {
            "version": 1,
            "algorithm": "sklearn-featurehasher-murmurhash3-32",
            "alternate_sign": False,
            "numeric_transform": "signed_log1p",
        }
        if any(payload.get(key) != value for key, value in expected.items()):
            raise ValueError("unsupported feature transformation contract")
        return cls(payload["schema"], payload["n_features"])
