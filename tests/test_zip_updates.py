"""Tests for updating a source ZIP without a Git metadata directory."""
import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

from tools.zip_update import _read_archive, update_zip_download


def make_archive(commit, files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(f"dimasbotyara-botyaraRP-{commit}/{name}", content)
    return buffer.getvalue()


def api_response(sha):
    response = Mock()
    response.raise_for_status.return_value = None
    response.json.return_value = {"sha": sha}
    return response


def archive_response(data):
    response = Mock()
    response.raise_for_status.return_value = None
    response.iter_content.return_value = [data]
    return response


class ZipUpdateTests(unittest.TestCase):
    def test_archive_rejects_path_traversal(self):
        with tempfile.TemporaryDirectory() as directory:
            archive_path = Path(directory) / "unsafe.zip"
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("project/../../outside.txt", "unsafe")
            with self.assertRaisesRegex(ValueError, "Unsafe path"):
                _read_archive(archive_path)

    def test_first_zip_update_preserves_user_data_and_records_revision(self):
        sha = "a" * 40
        archive = make_archive(sha, {"app.py": b"new app", "requirements.txt": b"Flask==3.1.3\n"})
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "app.py").write_bytes(b"old app")
            (root / ".env").write_text("SECRET_KEY=keep", encoding="utf-8")
            (root / "instance").mkdir()
            (root / "instance/app.db").write_bytes(b"database")
            with patch("tools.zip_update.requests.get", side_effect=[api_response(sha), archive_response(archive)]), \
                    patch("builtins.input", return_value="y"):
                changed, old_requirements, new_requirements = update_zip_download(root)

            self.assertTrue(changed)
            self.assertIsNone(old_requirements)
            self.assertEqual(new_requirements, b"Flask==3.1.3\n")
            self.assertEqual((root / "app.py").read_bytes(), b"new app")
            self.assertEqual((root / ".env").read_text(encoding="utf-8"), "SECRET_KEY=keep")
            self.assertEqual((root / "instance/app.db").read_bytes(), b"database")
            self.assertTrue((root / ".botyararp-update.json").is_file())

    def test_zip_update_refuses_to_overwrite_local_source_edits(self):
        old_sha, new_sha = "a" * 40, "b" * 40
        old_archive = make_archive(old_sha, {"app.py": b"managed source"})
        new_archive = make_archive(new_sha, {"app.py": b"new upstream source"})
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch("tools.zip_update.requests.get", side_effect=[api_response(old_sha), archive_response(old_archive)]), \
                    patch("builtins.input", return_value="yes"):
                update_zip_download(root)
            (root / "app.py").write_bytes(b"my local edits")
            with patch("tools.zip_update.requests.get", side_effect=[api_response(new_sha), archive_response(new_archive)]), \
                    patch("builtins.input") as prompt:
                with self.assertRaisesRegex(ValueError, "Local source edits"):
                    update_zip_download(root)
            prompt.assert_not_called()
            self.assertEqual((root / "app.py").read_bytes(), b"my local edits")


if __name__ == "__main__":
    unittest.main()
