from geohub_qgis.browser.buckets import ACCESS_BUCKETS, SERVER_BUCKETS, others_with_access, sort_by_title

ASSETS = [
    {"id": "1", "title": "b", "access": "org", "owner_id": "me"},
    {"id": "2", "title": "B", "access": "org", "owner_id": "x"},
    {"id": "3", "title": "a", "access": "public", "owner_id": "x"},
    {"id": "4", "title": "c", "access": "private", "owner_id": "x"},
]


def test_access_buckets_leave_out_my_own():
    assert [a["id"] for a in others_with_access(ASSETS, "org", "me")] == ["2"]
    assert [a["id"] for a in others_with_access(ASSETS, "public", "me")] == ["3"]


def test_unknown_caller_sees_everything_with_that_access():
    assert [a["id"] for a in others_with_access(ASSETS, "org", None)] == ["1", "2"]


def test_sort_is_case_insensitive_then_by_id():
    assert [a["id"] for a in sort_by_title(ASSETS)] == ["3", "1", "2", "4"]


def test_bucket_segments_are_unique():
    segments = [s for s, _, _ in SERVER_BUCKETS] + [s for s, _, _ in ACCESS_BUCKETS] + ["mine"]
    assert len(segments) == len(set(segments))
