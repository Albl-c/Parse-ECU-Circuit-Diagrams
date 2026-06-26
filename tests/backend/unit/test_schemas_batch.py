from backend.schemas import (
    BatchExtractResponse, BatchItemRejected, BatchItemSubmitted, BatchSummary,
)


def test_batch_response_dump_round_trip():
    r = BatchExtractResponse(
        submitted=[BatchItemSubmitted(
            filename="a.pdf", job_id="j1", slug="s1",
            poll_url="/jobs/j1")],
        rejected=[BatchItemRejected(
            filename="b.pdf", code="FILE_TOO_LARGE",
            message="文件太大", hint="提示")],
        summary=BatchSummary(total=2, submitted=1, rejected=1),
    )
    d = r.model_dump()
    assert d["summary"]["total"] == 2
    assert d["submitted"][0]["job_id"] == "j1"
    assert d["rejected"][0]["code"] == "FILE_TOO_LARGE"


def test_batch_response_empty_lists_default():
    r = BatchExtractResponse(summary=BatchSummary(total=0, submitted=0, rejected=0))
    assert r.submitted == []
    assert r.rejected == []
