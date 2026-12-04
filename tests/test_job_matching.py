"""Matching uploads to job folders: a missing match is fine, a wrong one is not."""
import pytest

from core import jobs

ICEBERG = {"id": "iceberg0001", "title": "Local AI Iceberg: Every Model I Run, From Easy to Insane",
           "published": "2026-11-20", "kind": "video"}
SAYING = {"id": "saying00001", "title": "Saying every local AI model I've run until you follow (Short)",
          "published": "2026-11-25", "kind": "short"}
OTHERS = [
    {"id": "other000001", "title": "How to Run Local AI on Your PC: Video, Music, Images and Chat",
     "published": "2026-11-05", "kind": "video"},
    {"id": "other000002", "title": "I Tested Every Qwen Image 2.1 Setting on My RTX 3060",
     "published": "2026-11-10", "kind": "video"},
    {"id": "other000003", "title": "reading my AI models folder out loud", "published": "2026-11-26", "kind": "video"},
]
F_ICE = "20261101_Local AI Iceberg"
F_SAY = "20261123_Saying as many local ai models I have actually run till you follow"
# What the Short's upload pack looks like: it names every model, and mentions the long video.
MODEL_SOUP = ("# UPLOAD PACK\n\n## Description\nFlux, Qwen Image 2.1, Wan 2.2, LTX 2.5, MiniMax H3, Ideogram, "
              "every local AI model I run on my RTX 3060 from easy to insane.\n"
              "Full video: Local AI Iceberg https://youtu.be/iceberg0001\n")


def _cands(**packs):
    return [{"id": F_ICE, "start": "2026-11-01", "title": "Local AI Iceberg", "pack": packs.get("ice", "")},
            {"id": F_SAY, "start": "2026-11-23", "pack": packs.get("say", ""),
             "title": "Saying as many local ai models I have actually run till you follow"}]


def _strip_dates(videos):
    return [dict(v, published="") for v in videos]


def test_each_folder_gets_its_own_upload():
    got = jobs.match_uploads(_cands(), [ICEBERG, SAYING, *OTHERS])
    assert got[F_ICE]["id"] == "iceberg0001" and got[F_SAY]["id"] == "saying00001"
    # the same without publish dates, and with the Short not marked as one
    loose = _strip_dates([ICEBERG, dict(SAYING, kind="video"), *OTHERS])
    got = jobs.match_uploads(_cands(), loose)
    assert got[F_ICE]["id"] == "iceberg0001" and got[F_SAY]["id"] == "saying00001"


@pytest.mark.parametrize("dated", [True, False])
def test_the_short_stays_unmatched_when_only_the_iceberg_is_live(dated):
    vids = [ICEBERG, *OTHERS] if dated else _strip_dates([ICEBERG, *OTHERS])
    got = jobs.match_uploads(_cands(say=MODEL_SOUP), vids)
    assert F_SAY not in got                                   # shared words (local, ai, models) are not evidence
    assert got.get(F_ICE, {}).get("id") == "iceberg0001"      # and it did not steal the match either
    rep = jobs.match_report(_cands(say=MODEL_SOUP), vids)[F_SAY]
    assert rep["video"] is None and rep["reason"] == ""
    assert "iceberg0001" in [c["id"] for c in rep["candidates"]]      # still offered for a manual pick


def test_only_the_iceberg_folder_missing_does_not_hand_it_to_the_short():
    cands = [c for c in _cands(say=MODEL_SOUP) if c["id"] == F_SAY]
    assert jobs.match_uploads(cands, [ICEBERG, *OTHERS]) == {}


def test_a_pin_wins_and_none_unlinks():
    cands = _cands()
    cands[1]["pin"] = "other000003"          # the owner says: this Short went up under another title
    rep = jobs.match_report(cands, [ICEBERG, SAYING, *OTHERS])
    assert rep[F_SAY]["video"]["id"] == "other000003" and rep[F_SAY]["reason"] == "pinned"
    assert rep[F_ICE]["video"]["id"] == "iceberg0001"
    cands[0]["pin"] = "none"
    rep = jobs.match_report(cands, [ICEBERG, SAYING, *OTHERS])
    assert rep[F_ICE]["video"] is None and rep[F_ICE]["reason"] == "unlinked"
    assert rep[F_ICE]["candidates"][0]["id"] == "iceberg0001"
    # a pinned upload is taken: nobody else gets it
    cands = _cands()
    cands[1]["pin"] = "iceberg0001"
    rep = jobs.match_report(cands, [ICEBERG, *OTHERS])
    assert rep[F_SAY]["video"]["id"] == "iceberg0001" and rep[F_ICE]["video"] is None


def test_a_link_in_the_files_wins_unless_it_is_only_a_mention():
    cands = [{"id": "a", "start": "2026-10-30", "title": "LTX VFX LoRAs", "pack": "", "links": ["vfx00000001"]},
             {"id": "b", "start": "2026-11-01", "title": "Something else", "pack": ""}]
    vids = [{"id": "vfx00000001", "title": "No Seedance 2.5 Needed: Free AI VFX in 2 to 4 Minutes",
             "published": "", "kind": "video"}]
    rep = jobs.match_report(cands, vids)
    assert rep["a"]["video"]["id"] == "vfx00000001" and rep["a"]["reason"] == "link"
    # the Short links the long video, whose own folder is named after it: not the Short's upload
    cands = _cands()
    cands[1]["links"] = ["iceberg0001"]
    rep = jobs.match_report(cands, [ICEBERG, *OTHERS])
    assert rep[F_SAY]["video"] is None and rep[F_ICE]["video"]["id"] == "iceberg0001"
    # two different uploads linked: the files do not single one out
    cands = [{"id": "a", "start": "2026-10-30", "title": "Unrelated name", "pack": "",
              "links": ["iceberg0001", "other000001"]}]
    assert jobs.match_uploads(cands, [ICEBERG, *OTHERS]) == {}


def test_equal_candidates_mean_no_match_and_are_listed():
    cands = [{"id": "a", "start": "2026-11-01", "title": "MiniMax H3", "pack": ""}]
    vids = [{"id": "h3000000001", "title": "MiniMax H3 on 12GB VRAM but Is It Actually Good?", "published": "", "kind": "video"},
            {"id": "h3000000002", "title": "MiniMax H3 on a 4GB Laptop?! I Didn't Think It Would Run", "published": "", "kind": "video"}]
    rep = jobs.match_report(cands, vids)["a"]
    assert rep["video"] is None and rep["reason"] == "ambiguous" and len(rep["candidates"]) == 2
    # one upload, two folders it fits equally: neither gets it
    cands = [{"id": "a", "start": "2026-11-01", "title": "MiniMax H3", "pack": ""},
             {"id": "b", "start": "2026-11-01", "title": "MiniMax H3 12GB", "pack": ""}]
    assert "a" not in jobs.match_uploads(cands, vids[:1])


def test_a_series_is_told_apart_by_date_and_old_uploads_are_out():
    cands = [{"id": "p2", "start": "2026-10-01", "title": "LTX Low VRAM Tricks", "pack": ""},
             {"id": "p3", "start": "2026-10-15", "title": "LTX Low VRAM Tricks", "pack": ""}]
    vids = [{"id": "part0000002", "title": "LTX Low VRAM Tricks (Part 2)", "published": "2026-10-10", "kind": "video"},
            {"id": "part0000003", "title": "LTX Low VRAM Tricks (Part 3)", "published": "2026-10-24", "kind": "video"},
            {"id": "part0000001", "title": "LTX Low VRAM Tricks", "published": "2026-06-01", "kind": "video"}]
    got = jobs.match_uploads(cands, vids)
    assert got["p2"]["id"] == "part0000002" and got["p3"]["id"] == "part0000003"


def test_a_pack_that_lists_every_word_is_not_a_title_line():
    cands = [{"id": "a", "start": "2026-11-01", "title": "Model roll call",
              "pack": "Description: free AI VFX, no Seedance 2.5 needed, in 2 to 4 minutes or so, plus Wan and LTX"}]
    vids = [{"id": "vfx00000001", "title": "No Seedance 2.5 Needed: Free AI VFX in 2 to 4 Minutes",
             "published": "2026-11-07", "kind": "video"}]
    assert jobs.match_uploads(cands, vids) == {}


@pytest.fixture
def board(tmp_path, monkeypatch):
    root = tmp_path / "yt"
    for name in (F_ICE, F_SAY):
        (root / name / "upload").mkdir(parents=True)
        (root / name / "SCRIPT.md").write_text("s")
    (root / F_SAY / "upload" / "UPLOAD PACK.md").write_text(MODEL_SOUP)
    monkeypatch.setenv("YOUTUBE_ROOT", str(root))
    jobs._cache.clear()
    jobs._cache.update(ts=0.0, root="", jobs=[])
    return tmp_path


def _publish(job):
    return next(s["status"] for s in job["stages"] if s["id"] == "publish")


def test_the_board_keeps_an_unmatched_job_unpublished_and_takes_a_pin(board):
    jobs.save_uploads(board, "@me", [ICEBERG, *OTHERS])
    by = {j["id"]: j for j in jobs.list_jobs(board, force=True)["jobs"]}
    say, ice = by[F_SAY], by[F_ICE]
    assert ice["published"]["id"] == "iceberg0001" and ice["match"]["reason"] == "title"
    assert say["published"] is None and say["publish_url"] == "" and _publish(say) == "todo"
    assert say["current"] != "done"                               # so the organiser will not archive it
    assert any(c["id"] == "iceberg0001" for c in say["match"]["candidates"])

    job = jobs.update_job(board, F_SAY, {"publish_pin": "https://youtube.com/shorts/other000003"})
    assert job["published"]["id"] == "other000003" and job["match"]["reason"] == "pinned"
    assert job["match"]["pin"] == "other000003" and _publish(job) == "done"
    job = jobs.update_job(board, F_SAY, {"publish_pin": ""})       # back to automatic: nothing sure
    assert job["published"] is None and job["match"]["pin"] == ""

    job = jobs.update_job(board, F_ICE, {"publish_pin": "none"})   # unlink a wrong one
    assert job["published"] is None and _publish(job) == "todo" and job["match"]["reason"] == "unlinked"
    assert jobs.update_job(board, F_ICE, {"publish_pin": "auto"})["published"]["id"] == "iceberg0001"
    with pytest.raises(ValueError):
        jobs.update_job(board, F_ICE, {"publish_pin": "not a video"})


def test_a_link_file_in_the_folder_is_read(board):
    (board / "yt" / F_SAY / "upload" / "published.txt").write_text("https://www.youtube.com/shorts/other000003\n")
    jobs.save_uploads(board, "@me", [ICEBERG, *OTHERS])
    job = jobs.get_job(board, F_SAY)
    assert job["published"]["id"] == "other000003" and job["match"]["reason"] == "link"
