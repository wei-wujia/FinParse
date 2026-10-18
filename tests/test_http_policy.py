"""Hosted preview boundaries without network, real models or production data."""
import os
import unittest
from unittest.mock import patch,MagicMock
from pipeline import http_policy as policy
from deploy_codespaces import codespaces_origin

class HostedPolicyTests(unittest.TestCase):
    def test_default_remains_loopback(self):
        with patch.dict(os.environ,{},clear=True):
            self.assertEqual('127.0.0.1',policy.bind_address())
            self.assertTrue(policy.allowed_host('127.0.0.1:8896',8896))
            self.assertTrue(policy.allowed_origin('http://localhost:8896','localhost:8896',8896))
            self.assertFalse(policy.allowed_host('evil.test',8896))
            self.assertEqual('',policy.cookie_security())

    def test_external_bind_requires_https_origin(self):
        with patch.dict(os.environ,{'FINPARSE_BIND_ADDRESS':'0.0.0.0'},clear=True):
            with self.assertRaises(ValueError):policy.bind_address()

    def test_exact_host_and_origin(self):
        origin='https://finparse-demo-8896.app.github.dev'
        with patch.dict(os.environ,{'FINPARSE_PUBLIC_ORIGIN':origin,'FINPARSE_BIND_ADDRESS':'0.0.0.0'},clear=True):
            self.assertEqual('0.0.0.0',policy.bind_address())
            self.assertTrue(policy.allowed_host('finparse-demo-8896.app.github.dev',8896))
            self.assertTrue(policy.allowed_origin(origin,'finparse-demo-8896.app.github.dev',8896))
            for host in ('localhost:8896','127.0.0.1:8896'):
                self.assertTrue(policy.allowed_origin(origin,host,8896))
                self.assertFalse(policy.allowed_origin('https://evil.test',host,8896))
                self.assertFalse(policy.allowed_origin('null',host,8896))
                self.assertFalse(policy.allowed_origin('http://'+host,host,8896))
            self.assertFalse(policy.allowed_origin(origin+'.evil.test','finparse-demo-8896.app.github.dev',8896))
            self.assertFalse(policy.allowed_origin('http://finparse-demo-8896.app.github.dev','finparse-demo-8896.app.github.dev',8896))
            self.assertFalse(policy.allowed_origin('http://localhost:8896','finparse-demo-8896.app.github.dev',8896))
            self.assertFalse(policy.allowed_host('finparse-demo-8896.app.github.dev.evil.test',8896))
            self.assertEqual('; Secure',policy.cookie_security())

    def test_invalid_public_urls_rejected(self):
        for url in ('http://demo.test','https://user:pass@demo.test','https://demo.test/path','https://demo.test?x=1','https://demo.test#fragment','https://demo.test:8443'):
            with self.subTest(url=url),patch.dict(os.environ,{'FINPARSE_PUBLIC_ORIGIN':url},clear=True):
                with self.assertRaises(ValueError):policy.public_origin()

    def test_codespaces_rewritten_origin_requires_browser_markers(self):
        public='https://finparse-demo-8896.app.github.dev'
        with patch.dict(os.environ,{'FINPARSE_PUBLIC_ORIGIN':public,'CODESPACE_NAME':'finparse-demo'},clear=True):
            for host in ('localhost:8896','127.0.0.1:8896','finparse-demo-8896.app.github.dev'):
                for origin in ('http://localhost:8896','http://127.0.0.1:8896'):
                    self.assertTrue(policy.allowed_origin(origin,host,8896,public,'same-origin'))
                    self.assertTrue(policy.allowed_origin(origin,host,8896,public,None))
                    self.assertTrue(policy.allowed_origin(origin,host,8896,public,''))
                    for marker,site in ((None,'same-origin'),(public,'same-site'),(public,'cross-site'),('https://evil.test','same-origin')):
                        self.assertFalse(policy.allowed_origin(origin,host,8896,marker,site))
                self.assertFalse(policy.allowed_origin('https://evil.test',host,8896,public,'same-origin'))
            self.assertFalse(policy.allowed_origin('http://localhost:8896','evil.test',8896,public,'same-origin'))
        with patch.dict(os.environ,{'FINPARSE_PUBLIC_ORIGIN':public},clear=True):
            self.assertFalse(policy.allowed_origin('http://localhost:8896','localhost:8896',8896,public,'same-origin'))

    def test_test_admin_exception_is_explicit_and_codespaces_only(self):
        public='https://demo-space-8896.app.github.dev'
        with patch.dict(os.environ,{'FINPARSE_PUBLIC_ORIGIN':public,'CODESPACE_NAME':'demo-space','FINPARSE_CODESPACES_TEST_ADMIN':'1'},clear=True):
            self.assertTrue(policy.codespaces_test_admin())
            with patch.dict(os.environ,{'CODESPACE_NAME':'another-space'}):self.assertFalse(policy.codespaces_test_admin())
            with patch.dict(os.environ,{'FINPARSE_CODESPACES_TEST_ADMIN':'0'}):self.assertFalse(policy.codespaces_test_admin())

    def test_codespaces_url_is_derived_without_user_host_input(self):
        self.assertEqual('https://example-space-8896.app.github.dev',codespaces_origin({'CODESPACE_NAME':'example-space'}))
        for env in ({},{'CODESPACE_NAME':'evil.test'},{'CODESPACE_NAME':'space','GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN':'evil.test'}):
            with self.assertRaises(ValueError):codespaces_origin(env)

    def test_empty_cloud_accounts_rejected(self):
        with patch.dict(os.environ,{'FINPARSE_PUBLIC_ORIGIN':'https://demo.test'},clear=True),patch('pipeline.access_control.configured',return_value=False):
            with self.assertRaises(ValueError):policy.require_hosted_accounts()

    def test_bundled_test_credentials_cannot_be_exposed(self):
        connection=MagicMock()
        connection.__enter__.return_value.execute.return_value.fetchall.return_value=[{'username':'admin','password':'hash'}]
        with (patch.dict(os.environ,{'FINPARSE_PUBLIC_ORIGIN':'https://demo.test'},clear=True),
              patch('pipeline.access_control.configured',return_value=True),
              patch('pipeline.access_control.connect',return_value=connection),
              patch('pipeline.access_control.password_ok',return_value=True)):
            with self.assertRaises(ValueError):policy.require_hosted_accounts()

    def test_local_test_accounts_still_work_without_public_mode(self):
        with patch.dict(os.environ,{},clear=True),patch('pipeline.access_control.configured',side_effect=AssertionError('Local mode should not add restrictions')):
            policy.require_hosted_accounts()

if __name__=='__main__':unittest.main()
