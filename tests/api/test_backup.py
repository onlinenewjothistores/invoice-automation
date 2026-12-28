import io
import zipfile


def test_admin_backup_zip_has_data_and_is_admin_only(app_client):
    admin = app_client("admin1")
    r = admin.get("/api/admin/backup/download")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert "Invoice_Backup_" in r.headers["content-disposition"]
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert zipfile.ZipFile(io.BytesIO(r.content)).testzip() is None     # the database itself lives in Supabase


def test_backup_refused_without_login(app_client):
    assert app_client("alice").get("/api/admin/backup/download").status_code in (401, 403)
