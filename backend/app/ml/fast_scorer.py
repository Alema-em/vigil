"""Vectorized IsolationForest scoring for one row at a time.

sklearn's decision_function on a single sample pays for input validation and a
Python walk over every tree. This scorer flattens the fitted trees once and
walks them in lockstep with numpy. The arithmetic follows sklearn 1.9 and 1.10
IsolationForest._compute_score_samples and decision_function.
"""

from __future__ import annotations

import logging
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)

# Verified against these sklearn minors. Other versions fall back to sklearn.
SUPPORTED_SKLEARN_MINORS = ("1.9", "1.10")

_TREE_LEAF = -1
_WARNED = False


def sklearn_minor(version: str) -> str:
    parts = version.split(".")
    if len(parts) < 2:
        return version
    return f"{parts[0]}.{parts[1]}"


def average_path_length(n_samples_leaf: np.ndarray | float | int) -> np.ndarray:
    """sklearn.ensemble._iforest._average_path_length without input checks."""
    n = np.asarray(n_samples_leaf, dtype=float)
    out = np.zeros(n.shape, dtype=float)
    mask_1 = n <= 1
    mask_2 = n == 2
    rest = ~(mask_1 | mask_2)
    out[mask_2] = 1.0
    if np.any(rest):
        nr = n[rest]
        out[rest] = 2.0 * (np.log(nr - 1.0) + np.euler_gamma) - 2.0 * (nr - 1.0) / nr
    return out


class FastIsolationScorer:
    """Walk every isolation tree in lockstep and return decision_function(x)."""

    def __init__(self, estimator: Any) -> None:
        trees = getattr(estimator, "estimators_", None)
        features = getattr(estimator, "estimators_features_", None)
        if not trees or features is None:
            raise ValueError("estimator is missing fitted isolation trees")
        if not hasattr(estimator, "offset_"):
            raise ValueError("estimator is missing IsolationForest fit attributes")
        max_samples = getattr(estimator, "_max_samples", None)
        if max_samples is None:
            max_samples = getattr(estimator, "max_samples_", None)
        if max_samples is None:
            raise ValueError("estimator is missing max_samples")

        n_trees = len(trees)
        node_counts = [int(tree.tree_.node_count) for tree in trees]
        max_nodes = max(node_counts)
        n_features = int(estimator.n_features_in_)
        max_features = int(getattr(estimator, "_max_features", n_features))
        subsample = max_features != n_features
        path_lengths = getattr(estimator, "_decision_path_lengths", None)
        avg_paths = getattr(estimator, "_average_path_length_per_tree", None)

        self.children_left = np.full((n_trees, max_nodes), _TREE_LEAF, dtype=np.int32)
        self.children_right = np.full((n_trees, max_nodes), _TREE_LEAF, dtype=np.int32)
        self.feature = np.zeros((n_trees, max_nodes), dtype=np.int32)
        self.threshold = np.zeros((n_trees, max_nodes), dtype=np.float64)
        self.leaf_value = np.zeros((n_trees, max_nodes), dtype=np.float64)
        self.feature_index = np.zeros((n_trees, n_features), dtype=np.int32)
        max_depth = 1

        for i, (tree, feat_idx) in enumerate(zip(trees, features, strict=True)):
            inner = tree.tree_
            n = int(inner.node_count)
            self.children_left[i, :n] = inner.children_left
            self.children_right[i, :n] = inner.children_right
            feat = np.asarray(inner.feature, dtype=np.int32)
            # Leaf feature ids are negative; keep them at 0 so gathers stay in range.
            feat = np.where(feat < 0, 0, feat)
            mapped = np.asarray(feat_idx, dtype=np.int32)
            if subsample:
                if feat.max(initial=0) >= mapped.shape[0]:
                    raise ValueError("tree feature index is outside the subsample")
                self.feature[i, :n] = mapped[feat]
            else:
                if feat.max(initial=0) >= n_features:
                    raise ValueError("tree feature index is outside the input")
                self.feature[i, :n] = feat
            self.feature_index[i, : mapped.shape[0]] = mapped
            self.threshold[i, :n] = inner.threshold
            if path_lengths is not None and avg_paths is not None:
                depths = np.asarray(path_lengths[i], dtype=float)
                avg = np.asarray(avg_paths[i], dtype=float)
            else:
                depths = np.asarray(inner.compute_node_depths(), dtype=float)
                avg = average_path_length(np.asarray(inner.n_node_samples, dtype=float))
            if depths.shape[0] != n or avg.shape[0] != n:
                raise ValueError("precomputed path arrays do not match the tree")
            self.leaf_value[i, :n] = depths + avg - 1.0
            max_depth = max(max_depth, int(np.max(depths)))

        self.n_trees = n_trees
        self.n_features = n_features
        self.max_depth = max_depth
        denom = n_trees * float(average_path_length(max_samples))
        self.denominator = denom
        self.offset = float(estimator.offset_)
        self._tree_ids = np.arange(n_trees)

    def decision_function(self, values: tuple[float, ...] | np.ndarray) -> float:
        """Match sklearn IsolationForest.decision_function for one row."""
        x = np.asarray(values, dtype=np.float32)
        if x.shape != (self.n_features,):
            raise ValueError(f"expected {self.n_features} features, got {x.shape}")
        nodes = np.zeros(self.n_trees, dtype=np.int32)
        tree_ids = self._tree_ids
        for _ in range(self.max_depth):
            left = self.children_left[tree_ids, nodes]
            at_leaf = left < 0
            feat = self.feature[tree_ids, nodes]
            thresh = self.threshold[tree_ids, nodes]
            go_left = x[feat] <= thresh
            nxt = np.where(go_left, left, self.children_right[tree_ids, nodes])
            nodes = np.where(at_leaf, nodes, nxt)
        depth_sum = float(self.leaf_value[tree_ids, nodes].sum())
        raw = 1.0 if self.denominator == 0.0 else float(2 ** (-depth_sum / self.denominator))
        # score_samples is the opposite of the paper score; decision subtracts offset_.
        return -raw - self.offset


def try_build_fast_scorer(estimator: Any) -> FastIsolationScorer | None:
    """Return a fast scorer, or None after logging one warning."""
    global _WARNED
    try:
        import sklearn

        minor = sklearn_minor(sklearn.__version__)
        if minor not in SUPPORTED_SKLEARN_MINORS:
            raise ValueError(f"sklearn {sklearn.__version__} is outside {SUPPORTED_SKLEARN_MINORS}")
        name = type(estimator).__name__
        if name != "IsolationForest":
            raise ValueError(f"expected IsolationForest, got {name}")
        return FastIsolationScorer(estimator)
    except Exception as exc:
        if not _WARNED:
            logger.warning("fast IsolationForest scorer unavailable (%s); using sklearn", exc)
            _WARNED = True
        return None
