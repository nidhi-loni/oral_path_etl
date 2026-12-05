"""Opt-in client for the OpenSpecimen Bulk Import API.

This module intentionally contains no server URL, credentials, or import
schema assumptions.  Those belong to the environment and command line, not
the source repository.
"""

import time
from pathlib import Path

import requests


class OpenSpecimenApiError(RuntimeError):
    """Raised when OpenSpecimen rejects an API request."""


class OpenSpecimenBulkImporter:
    """Upload one CSV and execute its OpenSpecimen bulk-import job."""

    def __init__(
        self,
        base_url,
        token,
        timeout=60,
        upload_path="import-jobs/input-file",
    ):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.upload_path = upload_path.strip("/")
        self.headers = {"X-OS-API-TOKEN": token}

    @classmethod
    def start_session(
        cls,
        base_url,
        login_name,
        password,
        domain_name="utah.edu",
        timeout=60,
    ):
        """Log in once and return the short-lived OpenSpecimen API token."""
        base_url = base_url.rstrip("/")
        response = requests.post(
            f"{base_url}/sessions",
            auth=(login_name, password),
            json={
                "loginName": login_name,
                "password": password,
                "domainName": domain_name,
            },
            timeout=timeout,
        )
        token = cls._json_response(
            response,
            "session login"
        ).get("token")

        if not token:
            raise OpenSpecimenApiError(
                "OpenSpecimen session response did not include token"
            )

        return token

    def _url(self, path):
        return f"{self.base_url}/{path.lstrip('/')}"

    @staticmethod
    def _raise_for_error(response, action):
        try:
            response.raise_for_status()
        except requests.RequestException as error:
            detail = response.text.strip()[:1000]
            suffix = f": {detail}" if detail else ""
            raise OpenSpecimenApiError(
                f"OpenSpecimen {action} failed "
                f"(HTTP {response.status_code}){suffix}"
            ) from error

    @staticmethod
    def _json_response(response, action):
        """Decode an expected JSON API response with a useful error."""
        OpenSpecimenBulkImporter._raise_for_error(response, action)

        try:
            return response.json()
        except requests.JSONDecodeError as error:
            content_type = response.headers.get("Content-Type", "unknown")
            raise OpenSpecimenApiError(
                f"OpenSpecimen {action} returned HTTP "
                f"{response.status_code}, but not JSON "
                f"(Content-Type: {content_type}). Verify that the API URL "
                "ends exactly with /openspecimen/rest/ng and is not a "
                "browser login or proxy URL."
            ) from error

    def upload_csv(self, path):
        """Upload a CSV and return the API-provided input file ID."""
        path = Path(path)

        with path.open("rb") as file:
            response = requests.post(
                self._url(self.upload_path),
                files={"file": (path.name, file, "text/csv")},
                headers=self.headers,
                timeout=self.timeout,
            )

        file_id = self._json_response(
            response,
            "CSV upload"
        ).get("fileId")

        if not file_id:
            raise OpenSpecimenApiError(
                "OpenSpecimen upload response did not include fileId"
            )

        return file_id

    def create_job(
        self,
        file_id,
        object_type,
        import_type,
        date_format,
        time_format,
        object_params=None,
        atomic=False,
    ):
        """Create a bulk-import job and return its job ID."""
        payload = {
            "objectType": object_type,
            "importType": import_type,
            "inputFileId": file_id,
            "dateFormat": date_format,
            "timeFormat": time_format,
            # Keep record-level failures in the job report instead of
            # rolling back a large import because of one bad source row.
            "atomic": atomic,
        }

        if object_params:
            payload["objectParams"] = object_params

        response = requests.post(
            self._url("import-jobs"),
            json=payload,
            headers={**self.headers, "Content-Type": "application/json"},
            timeout=self.timeout,
        )
        job_id = self._json_response(
            response,
            "job creation"
        ).get("id")

        if job_id is None:
            raise OpenSpecimenApiError(
                "OpenSpecimen job response did not include id"
            )

        return job_id

    def get_job(self, job_id):
        response = requests.get(
            self._url(f"import-jobs/{job_id}"),
            headers=self.headers,
            timeout=self.timeout,
        )
        return self._json_response(response, "job-status check")

    def verify_token(self):
        """Perform a read-only authenticated request before an import."""
        response = requests.get(
            self._url("collection-protocols"),
            params={"maxResults": 1},
            headers=self.headers,
            timeout=self.timeout,
        )
        self._raise_for_error(response, "token verification")

    def download_report(self, job_id, path):
        response = requests.get(
            self._url(f"import-jobs/{job_id}/output"),
            headers=self.headers,
            timeout=self.timeout,
        )
        self._raise_for_error(response, "report download")
        Path(path).write_bytes(response.content)

    def wait_for_completion(self, job_id, poll_seconds=5, timeout_seconds=3600):
        """Poll until the job finishes or the supplied deadline is reached."""
        deadline = time.monotonic() + timeout_seconds

        while True:
            job = self.get_job(job_id)
            status = job.get("status", "UNKNOWN")

            if status not in {"IN_PROGRESS", "PENDING", "QUEUED"}:
                return job

            if time.monotonic() >= deadline:
                raise OpenSpecimenApiError(
                    f"Timed out waiting for import job {job_id}"
                )

            time.sleep(poll_seconds)

