"""Verification documents: private files, staff-only reading, deletion after a week.

The file is never stored where a browser could reach it and there is no public
link anywhere. The only read path is the staff-only download endpoint. Seven
days after the account was verified the bytes are deleted and the metadata row
stays, so the record of the check outlives the paper.
"""

import os
import shutil
import tempfile
from datetime import date, timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from market import services
from market.models import (
    Policy,
    User,
    VerificationCheck,
    VerificationDocument,
    VerificationStatus,
)
from market.tests.factories import make_city, make_store, make_user

PDF_BYTES = b"%PDF-1.4\n% test clearance\n%%EOF\n"


class DocumentTestCase(TestCase):
    """Every test gets its own private document directory."""

    def setUp(self):
        self.docs_root = tempfile.mkdtemp(prefix="souq-docs-")
        self.addCleanup(shutil.rmtree, self.docs_root, True)
        self.settings_override = override_settings(VERIFICATION_DOCS_ROOT=self.docs_root)
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)

        self.client = APIClient()
        self.city = make_city()
        self.seller = make_user("+201111111112", User.Role.SELLER, "Seller", self.city)
        self.rider = make_user(
            "+201111111114", User.Role.DRIVER, "Rider", self.city, verified=False
        )
        self.buyer = make_user("+201111111111", User.Role.BUYER, "Buyer", self.city)
        self.admin = make_user("+201111111119", User.Role.ADMIN, "Admin", self.city)
        self.admin.is_staff = True
        self.admin.save()
        self.store = make_store(self.seller, self.city, "Store A", verified=False)

    def as_user(self, user):
        self.client.force_authenticate(user=user)
        return self.client

    def upload(self, user, kind="commercial_register", name="cr.pdf", body=PDF_BYTES):
        upload = SimpleUploadedFile(name, body, content_type="application/pdf")
        return self.as_user(user).post(
            "/api/verification/document/", {"kind": kind, "file": upload}, format="multipart"
        )

    def verify_seller_checks(self):
        for kind, reference in (
            (VerificationCheck.Kind.COMMERCIAL_REGISTER, "CR-2026-0042"),
            (VerificationCheck.Kind.SHOP_VISIT, "VISIT-2026-0007"),
        ):
            services.record_verification_check(kind, reference, store=self.store)
        services.accept_policy(self.seller, Policy.objects.get(slug="terms-sellers"))


class DocumentUploadTests(DocumentTestCase):
    def test_a_seller_uploads_one_document(self):
        response = self.upload(self.seller)
        self.assertEqual(response.status_code, 201, response.data)
        document = VerificationDocument.objects.get(user=self.seller)
        self.assertEqual(document.kind, "commercial_register")
        self.assertEqual(document.original_name, "cr.pdf")
        self.assertEqual(document.review, VerificationDocument.Review.PENDING)
        self.assertTrue(os.path.exists(document.file.path))
        # it really is outside the media root
        self.assertTrue(document.file.path.startswith(self.docs_root))

    def test_the_response_never_carries_a_url(self):
        response = self.upload(self.seller)
        self.assertEqual(response.status_code, 201)
        body = str(response.data)
        self.assertNotIn("http", body)
        self.assertNotIn("/media/", body)
        self.assertNotIn("file", response.data["document"])

    def test_the_storage_refuses_to_build_a_url(self):
        self.upload(self.seller)
        document = VerificationDocument.objects.get(user=self.seller)
        with self.assertRaises(ValueError):
            document.file.url

    def test_a_second_upload_replaces_the_first_and_deletes_its_bytes(self):
        self.upload(self.seller, name="first.pdf")
        first_path = VerificationDocument.objects.get(user=self.seller).file.path
        self.assertTrue(os.path.exists(first_path))

        response = self.upload(self.seller, kind="other", name="second.pdf")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(VerificationDocument.objects.filter(user=self.seller).count(), 1)
        document = VerificationDocument.objects.get(user=self.seller)
        self.assertEqual(document.original_name, "second.pdf")
        self.assertEqual(document.kind, "other")
        self.assertFalse(os.path.exists(first_path))
        self.assertTrue(os.path.exists(document.file.path))

    def test_only_a_pdf_or_an_image_is_accepted(self):
        upload = SimpleUploadedFile("notes.txt", b"hello", content_type="text/plain")
        response = self.as_user(self.seller).post(
            "/api/verification/document/", {"kind": "other", "file": upload}, format="multipart"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("file", response.data)

    def test_an_oversized_file_is_refused(self):
        with override_settings(VERIFICATION_DOCUMENT_MAX_BYTES=10):
            response = self.upload(self.seller, body=PDF_BYTES * 10)
        self.assertEqual(response.status_code, 400)
        self.assertIn("file", response.data)

    def test_a_rider_uploads_a_clearance(self):
        response = self.upload(self.rider, kind="police_clearance", name="clearance.pdf")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(
            VerificationDocument.objects.get(user=self.rider).kind, "police_clearance"
        )

    def test_a_buyer_cannot_upload(self):
        response = self.upload(self.buyer, kind="other")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(VerificationDocument.objects.filter(user=self.buyer).exists())

    def test_the_owner_can_see_their_own_document_metadata(self):
        self.upload(self.seller)
        response = self.as_user(self.seller).get("/api/verification/document/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["document"]["original_name"], "cr.pdf")
        self.assertNotIn("file", response.data["document"])

        payload = self.as_user(self.seller).get("/api/verification/").data
        self.assertEqual(payload["document"]["review"], "pending")


class DocumentReviewTests(DocumentTestCase):
    def test_verifying_the_account_marks_the_document_accepted(self):
        self.upload(self.seller)
        self.verify_seller_checks()
        response = self.as_user(self.admin).post(
            f"/api/admin/stores/{self.store.id}/verification/",
            {"status": "verified"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        document = VerificationDocument.objects.get(user=self.seller)
        self.assertEqual(document.review, VerificationDocument.Review.ACCEPTED)
        self.assertEqual(document.reviewed_by_id, self.admin.id)
        self.assertIsNotNone(document.reviewed_at)

    def test_rejecting_keeps_the_reason_on_the_document(self):
        self.upload(self.seller)
        response = self.as_user(self.admin).post(
            f"/api/admin/stores/{self.store.id}/verification/",
            {"status": "rejected", "reason": "الفيش منتهي"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        document = VerificationDocument.objects.get(user=self.seller)
        self.assertEqual(document.review, VerificationDocument.Review.REJECTED)
        self.assertIn("منتهي", document.review_note)

    def test_only_staff_can_download_the_file(self):
        self.upload(self.seller)
        document = VerificationDocument.objects.get(user=self.seller)
        for user in (self.seller, self.rider, self.buyer):
            response = self.as_user(user).get(f"/api/admin/documents/{document.id}/file/")
            self.assertEqual(response.status_code, 403, user.phone)

        response = self.as_user(self.admin).get(f"/api/admin/documents/{document.id}/file/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), PDF_BYTES)
        self.assertIn("attachment", response["Content-Disposition"])

    def test_the_queue_lists_documents_without_files(self):
        self.upload(self.seller)
        queue = self.as_user(self.admin).get("/api/admin/documents/").data
        self.assertEqual(len(queue), 1)
        self.assertEqual(queue[0]["review"], "pending")
        self.assertTrue(queue[0]["has_file"])

    def test_an_anonymous_caller_cannot_download(self):
        self.upload(self.seller)
        document = VerificationDocument.objects.get(user=self.seller)
        response = APIClient().get(f"/api/admin/documents/{document.id}/file/")
        self.assertEqual(response.status_code, 401)


class DocumentPurgeTests(DocumentTestCase):
    def verified_seller_with_document(self, verified_at):
        self.upload(self.seller)
        self.verify_seller_checks()
        services.set_store_verification(self.store, VerificationStatus.VERIFIED, by=self.admin)
        self.store.refresh_from_db()
        self.store.verified_at = verified_at
        self.store.save(update_fields=["verified_at"])
        return VerificationDocument.objects.get(user=self.seller)

    def test_the_file_is_gone_a_week_after_verification_and_the_metadata_stays(self):
        document = self.verified_seller_with_document(timezone.now() - timedelta(days=8))
        path = document.file.path
        self.assertTrue(os.path.exists(path))
        metadata = (document.kind, document.original_name, document.byte_size, document.review)

        result = services.purge_verification_documents()

        self.assertEqual(result["deleted"], 1)
        self.assertFalse(os.path.exists(path))

        document.refresh_from_db()
        self.assertIsNotNone(document.purged_at)
        self.assertFalse(document.file)
        self.assertEqual(
            (document.kind, document.original_name, document.byte_size, document.review),
            metadata,
        )
        self.assertEqual(document.review, VerificationDocument.Review.ACCEPTED)
        self.assertEqual(document.reviewed_by_id, self.admin.id)

    def test_a_fresh_verification_keeps_its_file(self):
        document = self.verified_seller_with_document(timezone.now() - timedelta(days=2))
        path = document.file.path
        result = services.purge_verification_documents()
        self.assertEqual(result["deleted"], 0)
        self.assertTrue(os.path.exists(path))
        document.refresh_from_db()
        self.assertIsNone(document.purged_at)

    def test_an_unverified_account_keeps_its_file(self):
        self.upload(self.seller)
        document = VerificationDocument.objects.get(user=self.seller)
        result = services.purge_verification_documents()
        self.assertEqual(result["deleted"], 0)
        self.assertTrue(os.path.exists(document.file.path))

    def test_the_purge_is_idempotent(self):
        document = self.verified_seller_with_document(timezone.now() - timedelta(days=8))
        first = services.purge_verification_documents()
        second = services.purge_verification_documents()
        self.assertEqual(first["deleted"], 1)
        self.assertEqual(second["deleted"], 0)
        self.assertEqual(VerificationDocument.objects.count(), 1)

    def test_the_command_runs_and_reports(self):
        from io import StringIO

        from django.core.management import call_command

        self.verified_seller_with_document(timezone.now() - timedelta(days=8))
        out = StringIO()
        call_command("purge_verification_documents", stdout=out)
        self.assertIn("1 document file(s) deleted", out.getvalue())
        out = StringIO()
        call_command("purge_verification_documents", stdout=out)
        self.assertIn("0 document file(s) deleted", out.getvalue())

    def test_the_rider_clearance_is_purged_too(self):
        self.upload(self.rider, kind="police_clearance")
        services.accept_policy(self.rider, Policy.objects.get(slug="terms-riders"))
        services.record_verification_check(
            VerificationCheck.Kind.POLICE_CLEARANCE, "PC-1", driver=self.rider
        )
        services.set_driver_verification(self.rider, VerificationStatus.VERIFIED, by=self.admin)
        profile = services.driver_profile_for(self.rider, create=False)
        profile.verified_at = timezone.now() - timedelta(days=30)
        profile.save(update_fields=["verified_at"])

        document = VerificationDocument.objects.get(user=self.rider)
        path = document.file.path
        result = services.purge_verification_documents()
        self.assertEqual(result["deleted"], 1)
        self.assertFalse(os.path.exists(path))
        self.assertIsNotNone(VerificationDocument.objects.get(user=self.rider).purged_at)
