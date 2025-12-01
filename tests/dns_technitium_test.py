# Copyright 2025 certbot-dns-technitium contributors
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Tests for certbot_dns_technitium.dns_technitium."""

import sys
import unittest
from unittest import mock

import pytest
import requests
from requests.exceptions import RequestException
from certbot import errors
from certbot.compat import os
from certbot.plugins import dns_test_common
from certbot.plugins.dns_test_common import DOMAIN
from certbot.tests import util as test_util

API_URL = "https://dns.example.com:53443"
API_TOKEN = "an-api-token"
RECORD_NAME = "_acme-challenge.example.com"
RECORD_VALUE = "test-validation-value"
ZONE = "example.com"


class AuthenticatorTest(test_util.TempDirTestCase, dns_test_common.BaseAuthenticatorTest):
    def setUp(self):
        from certbot_dns_technitium.dns_technitium import Authenticator

        super().setUp()
        path = os.path.join(self.tempdir, "file.ini")
        dns_test_common.write(
            {"dns_technitium_api_url": API_URL, "dns_technitium_api_token": API_TOKEN}, path
        )
        self.config = mock.MagicMock(
            dns_technitium_credentials=path, dns_technitium_propagation_seconds=0
        )  # don't wait during tests
        self.auth = Authenticator(self.config, "dns-technitium")

        # Mock requests to avoid actual API calls
        self.requests_patcher = mock.patch("certbot_dns_technitium.dns_technitium.requests")
        self.mock_requests = self.requests_patcher.start()

        # Mock time.sleep to avoid waiting during tests
        self.sleep_patcher = mock.patch("certbot_dns_technitium.dns_technitium.time.sleep")
        self.mock_sleep = self.sleep_patcher.start()

        # Set up credentials manually for tests
        # This simulates what _setup_credentials would do
        self.auth.api_url = API_URL
        self.auth.api_token = API_TOKEN

    def tearDown(self):
        self.requests_patcher.stop()
        self.sleep_patcher.stop()
        super().tearDown()

    def _setup_mock_zones_list(self, zones):
        """Helper to mock the zones list API response."""
        mock_response = mock.MagicMock()
        mock_response.json.return_value = {"status": "ok", "response": zones}
        mock_response.raise_for_status = mock.MagicMock()
        # Set return_value for get calls (zones list)
        self.mock_requests.get.return_value = mock_response
        return mock_response

    def _setup_mock_add_record(self, success=True, error_message=None):
        """Helper to mock the add record API response."""
        mock_response = mock.MagicMock()
        if success:
            mock_response.json.return_value = {"status": "ok"}
        else:
            mock_response.json.return_value = {
                "status": "error",
                "errorMessage": error_message or "Unknown error",
            }
        mock_response.raise_for_status = mock.MagicMock()
        self.mock_requests.post.return_value = mock_response
        return mock_response

    @test_util.patch_display_util()
    def test_perform(self, unused_mock_get_utility):
        """Test successful TXT record creation."""
        # Mock zone listing
        self._setup_mock_zones_list([{"name": ZONE, "type": "Primary"}])

        # Mock record addition
        self._setup_mock_add_record(success=True)

        self.auth.perform([self.achall])

        # Verify zone listing was called
        self.mock_requests.get.assert_called_once()
        call_args = self.mock_requests.get.call_args
        assert API_URL in call_args[0][0]
        assert "zones/list" in call_args[0][0]

        # Verify record addition was called
        self.mock_requests.post.assert_called_once()
        call_args = self.mock_requests.post.call_args
        assert "zones/records/add" in call_args[0][0]
        assert call_args[1]["params"]["domain"] == f"_acme-challenge.{DOMAIN}"
        assert call_args[1]["params"]["zone"] == ZONE
        assert call_args[1]["params"]["type"] == "TXT"
        assert call_args[1]["params"]["text"] == mock.ANY

    def test_cleanup(self):
        """Test successful TXT record deletion."""
        # Mock zone listing (first get call)
        zone_list_response = mock.MagicMock()
        zone_list_response.json.return_value = {"status": "ok", "response": [{"name": ZONE, "type": "Primary"}]}
        zone_list_response.raise_for_status = mock.MagicMock()

        # Mock record listing for cleanup (second get call)
        mock_get_response = mock.MagicMock()
        mock_get_response.json.return_value = {
            "status": "ok",
            "response": {
                "records": [
                    {
                        "name": f"_acme-challenge.{DOMAIN}",
                        "type": "TXT",
                        "rData": RECORD_VALUE,
                    }
                ]
            },
        }
        mock_get_response.raise_for_status = mock.MagicMock()
        
        # Set up side_effect for multiple get calls
        self.mock_requests.get.side_effect = [
            zone_list_response,  # First call: zone listing
            mock_get_response,    # Second call: record listing
        ]

        # Mock record deletion
        delete_response = mock.MagicMock()
        delete_response.json.return_value = {"status": "ok"}
        delete_response.raise_for_status = mock.MagicMock()
        self.mock_requests.post.return_value = delete_response

        # _attempt_cleanup | pylint: disable=protected-access
        self.auth._attempt_cleanup = True
        self.auth.cleanup([self.achall])

        # Verify deletion was called
        delete_calls = [c for c in self.mock_requests.post.call_args_list if "delete" in c[0][0]]
        assert len(delete_calls) > 0

    def test_no_creds(self):
        """Test error when no credentials are provided."""
        dns_test_common.write({}, self.config.dns_technitium_credentials)
        with pytest.raises(errors.PluginError):
            self.auth.perform([self.achall])

    def test_missing_api_url(self):
        """Test error when API URL is missing."""
        dns_test_common.write({"dns_technitium_api_token": API_TOKEN}, self.config.dns_technitium_credentials)
        with pytest.raises(errors.PluginError):
            self.auth.perform([self.achall])

    def test_missing_api_token(self):
        """Test error when API token is missing."""
        dns_test_common.write({"dns_technitium_api_url": API_URL}, self.config.dns_technitium_credentials)
        with pytest.raises(errors.PluginError):
            self.auth.perform([self.achall])

    @test_util.patch_display_util()
    def test_zone_not_found(self, unused_mock_get_utility):
        """Test error when zone is not found."""
        # Mock zone listing with no matching zones
        self._setup_mock_zones_list([{"name": "otherzone.com", "type": "Primary"}])

        with pytest.raises(errors.PluginError, match="Could not find zone"):
            self.auth.perform([self.achall])

    @test_util.patch_display_util()
    def test_zone_list_error(self, unused_mock_get_utility):
        """Test error when zone listing fails."""
        mock_response = mock.MagicMock()
        mock_response.json.return_value = {"status": "error", "errorMessage": "Invalid token"}
        mock_response.raise_for_status = mock.MagicMock()
        self.mock_requests.get.return_value = mock_response

        with pytest.raises(errors.PluginError, match="Failed to list zones"):
            self.auth.perform([self.achall])

    @test_util.patch_display_util()
    def test_add_record_error(self, unused_mock_get_utility):
        """Test error when adding record fails."""
        # Mock zone listing
        self._setup_mock_zones_list([{"name": ZONE, "type": "Primary"}])

        # Mock record addition failure
        self._setup_mock_add_record(success=False, error_message="Zone not found")

        with pytest.raises(errors.PluginError, match="Failed to add TXT record"):
            self.auth.perform([self.achall])

    @test_util.patch_display_util()
    def test_network_error(self, unused_mock_get_utility):
        """Test error when network request fails."""
        from requests.exceptions import RequestException

        # Mock network error
        self.mock_requests.get.side_effect = RequestException("Connection error")

        with pytest.raises(errors.PluginError, match="Error finding zone"):
            self.auth.perform([self.achall])

    @test_util.patch_display_util()
    def test_zone_matching(self, unused_mock_get_utility):
        """Test that the correct zone is selected for subdomains."""
        # Mock zone listing with multiple zones
        zones = [
            {"name": "com", "type": "Primary"},
            {"name": "example.com", "type": "Primary"},
            {"name": "sub.example.com", "type": "Primary"},
        ]
        self._setup_mock_zones_list(zones)

        # Mock record addition
        self._setup_mock_add_record(success=True)

        # Test with subdomain
        self.auth.perform([self.achall])

        # Verify the most specific zone (example.com) was selected
        call_args = self.mock_requests.post.call_args
        assert call_args[1]["params"]["zone"] == "example.com"

    @test_util.patch_display_util()
    def test_propagation_seconds(self, unused_mock_get_utility):
        """Test that propagation seconds are respected."""
        # Mock zone listing
        self._setup_mock_zones_list([{"name": ZONE, "type": "Primary"}])

        # Mock record addition
        self._setup_mock_add_record(success=True)

        # Set propagation seconds
        self.config.dns_technitium_propagation_seconds = 30

        self.auth.perform([self.achall])

        # Verify sleep was called (though we mock it)
        # The actual sleep time depends on the implementation
        assert self.mock_sleep.called


if __name__ == "__main__":
    sys.exit(pytest.main(sys.argv[1:] + [__file__]))  # pragma: no cover

