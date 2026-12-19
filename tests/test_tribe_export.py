"""Tests for scripts/tribe_export.py: region masks and normalization (no TRIBE, no download)."""

import numpy as np
import pytest

from scripts.tribe_export import (
    N_VERTICES,
    N_VERTICES_HEMI,
    REGION_LABELS,
    normalize_activations,
    region_masks_from_labels,
)


def _labels(name_for_vertex):
    return np.array([name_for_vertex(i) for i in range(N_VERTICES_HEMI)], dtype=object)


class TestRegionMasks:

    def test_regions_do_not_share_labels(self):
        names = [n for labels in REGION_LABELS.values() for n in labels]
        assert len(names) == len(set(names))

    def test_mask_follows_labels_not_vertex_order(self):
        # precentral on even vertices of the left hemisphere only
        lh = _labels(lambda i: "precentral" if i % 2 == 0 else "insula")
        rh = _labels(lambda i: "insula")
        masks = region_masks_from_labels(lh, rh)
        assert masks["motor"].shape == (N_VERTICES,)
        assert masks["motor"][:N_VERTICES_HEMI:2].all()
        assert not masks["motor"][1:N_VERTICES_HEMI:2].any()
        assert not masks["motor"][N_VERTICES_HEMI:].any()

    def test_right_hemisphere_is_offset(self):
        lh = _labels(lambda i: "unknown")
        rh = _labels(lambda i: "cuneus" if i == 5 else "unknown")
        masks = region_masks_from_labels(lh, rh)
        assert np.flatnonzero(masks["occipital"]).tolist() == [N_VERTICES_HEMI + 5]

    def test_unassigned_labels_belong_to_no_region(self):
        lh = _labels(lambda i: "insula")
        rh = _labels(lambda i: "posteriorcingulate")
        masks = region_masks_from_labels(lh, rh)
        assert not any(m.any() for m in masks.values())

    def test_wrong_vertex_count(self):
        with pytest.raises(ValueError):
            region_masks_from_labels(["precentral"] * 10, ["precentral"] * 10)


class TestNormalize:

    def test_min_max(self):
        out = normalize_activations({"a": 1.0, "b": 3.0, "c": 2.0})
        assert out == {"a": 0.0, "b": 1.0, "c": 0.5}

    def test_flat(self):
        assert normalize_activations({"a": 2.0, "b": 2.0}) == {"a": 0.5, "b": 0.5}
