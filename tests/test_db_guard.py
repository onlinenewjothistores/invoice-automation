"""The tests must never reach the live database. All addresses below are made up."""
import os

import pytest

from tests.db_guard import UnsafeTestDatabase, safe_test_url

LIVE = "postgresql://postgres.liveref:pw@aws-0-x.pooler.supabase.com:5432/postgres"
TEST = "postgresql://postgres.testref:pw@aws-0-x.pooler.supabase.com:5432/postgres"


def test_a_different_project_is_accepted():
    assert safe_test_url({}, {"APP_DATABASE_URL": LIVE, "APP_TEST_DATABASE_URL": TEST}) == TEST


def test_no_test_database_means_none_even_when_a_live_one_is_set():
    assert safe_test_url({}, {"APP_DATABASE_URL": LIVE}) == ""


@pytest.mark.parametrize("same", [
    LIVE,
    "postgresql://postgres:other@db.liveref.supabase.co:5432/postgres",                       # direct address
    "postgresql://postgres.liveref:pw@aws-0-y.pooler.supabase.com:6543/postgres",             # other pooler/port
    "host=db.liveref.supabase.co user=postgres password=pw dbname=postgres",                  # key=value form
])
def test_the_live_project_is_refused_in_any_form(same):
    with pytest.raises(UnsafeTestDatabase):
        safe_test_url({}, {"APP_DATABASE_URL": LIVE, "APP_TEST_DATABASE_URL": same})


def test_the_live_address_is_checked_from_both_the_shell_and_the_env_file():
    with pytest.raises(UnsafeTestDatabase):
        safe_test_url({"APP_DATABASE_URL": LIVE}, {"APP_DATABASE_URL": TEST.replace("testref", "x"),
                                                   "APP_TEST_DATABASE_URL": LIVE})


def test_unidentifiable_supabase_address_is_refused():
    with pytest.raises(UnsafeTestDatabase):
        safe_test_url({}, {"APP_DATABASE_URL": LIVE,
                           "APP_TEST_DATABASE_URL": "postgresql://postgres:pw@aws-0-x.pooler.supabase.com/postgres"})


def test_this_run_does_not_load_the_env_file():
    assert os.environ["APP_LOAD_DOTENV"] == "0"
    live_in_run = os.environ.get("APP_DATABASE_URL", "")
    assert live_in_run in ("", os.environ.get("APP_TEST_DATABASE_URL"))
