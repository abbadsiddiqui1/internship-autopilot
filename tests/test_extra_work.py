"""Forms that ask for a video or a project made for the application aren't Easy apply."""
from internship_autopilot import roles
from internship_autopilot.classify import extra_work
from internship_autopilot.prep import run_prep
from internship_autopilot.sync import run_sync

from .conftest import NOW, listing
from .test_prep import ROLE, gh_posting, me  # noqa: F401

YOUTUBE = {"required": True, "label": "Please include a shareable YouTube link to your Creative Project submission (required).",
           "description": None, "fields": [{"name": "question_yt", "type": "textarea", "values": []}]}


def q(label, required=True, type="textarea", description=None):
    return {"label": label, "required": required, "type": type, "description": description}


def test_which_questions_count_as_extra_work():
    assert extra_work([q("Attach your link to your Loom video here.")])
    assert extra_work([q("Creative Project", type="file")])
    assert extra_work([q("Link to your take-home assignment", type="text")])
    assert not extra_work([q("Portfolio, Video, or Website Link", required=False, type="text")])  # optional
    assert not extra_work([q("Video Cover Letter", type="select", description="Send a video cover letter")])  # Yes/No
    assert not extra_work([q("Why do you want to work here?")])


def test_a_role_asking_for_a_video_leaves_easy_apply_and_stays_out_after_sync(me, conn, upstream):  # noqa: F811
    upstream.publish([listing(ROLE["id"], url=ROLE["url"])], readme_count=1)
    run_sync(me, conn, now=NOW)
    assert roles.get_role(conn, ROLE["id"])["tier"] == "Easy apply"
    run_prep(me, conn, ROLE, gh_posting([YOUTUBE]), None)
    r = roles.get_role(conn, ROLE["id"])
    assert r["tier"] == "Everything else" and "YouTube" in r["tier_reason"]
    run_sync(me, conn, now=NOW)
    assert roles.get_role(conn, ROLE["id"])["tier"] == "Everything else"
