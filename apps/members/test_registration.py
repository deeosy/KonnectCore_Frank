"""Regression tests for the professional Add Member workflow."""
from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from PIL import Image

from apps.groups.models import StructureUnit
from apps.members.form_tokens import FIELD_NAME
from apps.members.forms import MemberForm
from apps.members.models import Member

from .tests import MemberFixture, TINY_PNG, TEST_MEDIA_ROOT


@override_settings(MEDIA_ROOT=TEST_MEDIA_ROOT)
class MemberRegistrationTests(MemberFixture):
    def setUp(self):
        super().setUp()
        self.login_as(self.alpha_admin, self.alpha)

    def form_data(self, number, **overrides):
        data = self.member_payload(number, **overrides)
        data.pop("id_front", None)
        data.update(id_type="", id_number="", id_document_name="", id_issuing_authority="")
        return data

    def test_phone_formats_are_validated_for_members_and_next_of_kin(self):
        for number in ("0241234567", "+233241234567", "0201234567"):
            with self.subTest(number=number):
                form = MemberForm(
                    data=self.form_data("A-PHONE", phone=number, nok_phone=number),
                    organisation=self.alpha,
                )
                self.assertTrue(form.is_valid(), form.errors)

        for number in ("12345", "+2331234567", "+254712345678", "02412345678"):
            with self.subTest(number=number):
                form = MemberForm(
                    data=self.form_data("A-PHONE-BAD", phone=number),
                    organisation=self.alpha,
                )
                self.assertFalse(form.is_valid())
                self.assertIn("valid Ghana phone", str(form.errors["phone"]))

    def test_model_validation_rejects_invalid_phone_on_imports(self):
        member = Member(
            organisation=self.alpha, created_by=self.alpha_admin,
            updated_by=self.alpha_admin, membership_number="A-BAD-PHONE",
            first_name="Kojo", last_name="Mensah", phone="+2331",
        )
        with self.assertRaises(ValidationError) as caught:
            member.full_clean()
        self.assertIn("phone", caught.exception.message_dict)

    def test_name_validation_rejects_markup_but_keeps_unicode_names(self):
        form = MemberForm(
            data=self.form_data("A-NAME", first_name="<script>", last_name="Mensah"),
            organisation=self.alpha,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("First name", str(form.errors["first_name"]))

        form = MemberForm(
            data=self.form_data("A-NAME-OK", first_name="Àmà", last_name="O'Connor"),
            organisation=self.alpha,
        )
        self.assertTrue(form.is_valid(), form.errors)

    def test_nok_other_requires_and_saves_custom_relationship(self):
        missing = MemberForm(
            data=self.form_data(
                "A-NOK-EMPTY", nok_relationship="other", nok_relationship_other=""
            ),
            organisation=self.alpha,
        )
        self.assertFalse(missing.is_valid())
        self.assertIn("nok_relationship_other", missing.errors)

        response = self.client.post(reverse("member_create"), self.member_payload(
            "A-NOK-CUSTOM", nok_relationship="other", nok_relationship_other="Brother",
        ))
        self.assertRedirects(response, reverse("member_detail", args=[
            Member.objects.get(membership_number="A-NOK-CUSTOM").pk
        ]))
        self.assertEqual(
            Member.objects.get(membership_number="A-NOK-CUSTOM").nok_relationship,
            "Brother",
        )

    def test_existing_free_text_relationship_is_not_destroyed_on_submit(self):
        response = self.client.post(reverse("member_create"), self.member_payload(
            "A-NOK-LEGACY", nok_relationship="Brother",
        ))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            Member.objects.get(membership_number="A-NOK-LEGACY").nok_relationship,
            "Brother",
        )

    def test_membership_number_is_generated_and_read_only_until_override(self):
        response = self.client.get(reverse("member_create"))
        self.assertContains(response, 'readonly="readonly"')
        self.assertContains(response, 'name="override_membership_number"')
        self.assertContains(response, 'value="A-002"')
        self.assertContains(response, "data-member-form")

        response = self.client.post(reverse("member_create"), self.member_payload(
            "A-OVERRIDE", override_membership_number="on",
        ))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            Member.objects.filter(organisation=self.alpha, membership_number="A-OVERRIDE").exists()
        )

    def test_save_and_add_another_returns_to_a_fresh_form(self):
        response = self.client.post(reverse("member_create"), {
            **self.member_payload("A-AGAIN"), "next": "another",
        })
        self.assertRedirects(response, reverse("member_create"))
        self.assertTrue(Member.objects.filter(membership_number="A-AGAIN").exists())
        fresh = self.client.get(reverse("member_create"))
        self.assertNotEqual(
            fresh.context["member_submission_key"],
            response.wsgi_request.POST.get(FIELD_NAME),
        )

    def test_replayed_submission_key_is_rejected(self):
        form_page = self.client.get(reverse("member_create"))
        token = form_page.context[FIELD_NAME]
        first = self.member_payload("A-ONCE")
        first[FIELD_NAME] = token
        self.assertRedirects(
            self.client.post(reverse("member_create"), first),
            reverse("member_detail", args=[Member.objects.get(membership_number="A-ONCE").pk]),
        )
        before = Member.objects.count()
        replay = self.member_payload("A-TWICE")
        replay[FIELD_NAME] = token
        response = self.client.post(reverse("member_create"), replay)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "already submitted")
        self.assertEqual(Member.objects.count(), before)

    def test_layout_actions_and_scripts_are_available(self):
        response = self.client.get(reverse("member_create"))
        for legend in (
            "Member information", "Identification", "Next of kin",
            "Other details", "Farm details",
        ):
            self.assertContains(response, f"<legend>{legend}")
        self.assertContains(response, "data-nok-custom")
        self.assertNotContains(response, 'data-nok-custom class="is-hidden"')
        self.assertContains(response, "Save and add another")
        self.assertContains(response, "Save member")
        self.assertContains(response, "/static/js/member_form.js")
        self.assertContains(response, "/static/js/farm_location.js")

    def test_edit_previews_use_private_tenant_checked_routes(self):
        data = self.member_payload(
            "A-PREVIEW",
            id_front=SimpleUploadedFile("front.png", TINY_PNG, content_type="image/png"),
            id_back=SimpleUploadedFile("back.png", TINY_PNG, content_type="image/png"),
            photo=SimpleUploadedFile("photo.png", TINY_PNG, content_type="image/png"),
        )
        self.client.post(reverse("member_create"), data)
        member = Member.objects.get(membership_number="A-PREVIEW")
        response = self.client.get(reverse("member_edit", args=[member.pk]))
        self.assertContains(response, reverse("member_id_photo", args=[member.pk, "front"]))
        self.assertContains(response, reverse("member_id_photo", args=[member.pk, "back"]))
        self.assertContains(response, reverse("member_photo", args=[member.pk]))
        self.assertNotContains(response, member.id_front.url)

    def test_map_helper_explains_permission_and_validates_ranges(self):
        script = Path(settings.BASE_DIR, "static", "js", "farm_location.js").read_text(encoding="utf-8")
        self.assertIn("Used only to fill farm coordinates", script)
        self.assertIn("Latitude must be between -90 and 90.", script)
        self.assertIn("Longitude must be between -180 and 180.", script)

    def test_large_identification_image_is_reduced_before_storage(self):
        buffer = BytesIO()
        Image.linear_gradient("L").resize((2200, 1500)).convert("RGB").save(buffer, format="PNG")
        uploaded = SimpleUploadedFile("large-id.png", buffer.getvalue(), content_type="image/png")

        response = self.client.post(reverse("member_create"), self.member_payload(
            "A-RESIZED", id_type=Member.IDType.GHANA_CARD,
            id_number="1234567890", id_front=uploaded,
        ))
        self.assertEqual(response.status_code, 302)
        member = Member.objects.get(membership_number="A-RESIZED")
        self.assertTrue(member.id_front.name.endswith(".jpg"))
        with Image.open(member.id_front.path) as stored:
            self.assertLessEqual(max(stored.size), 1600)
        self.assertLessEqual(member.id_front.size, 5 * 1024 * 1024)

    def test_other_identification_help_and_override_position(self):
        response = self.client.get(reverse("member_create"))
        self.assertContains(response, "Required when the document type is Other.")
        self.assertContains(
            response,
            "Filled automatically for standard documents; edit if needed. Required for Other.",
        )
        self.assertContains(response, 'class="form-section-wide override-row"')
        self.assertContains(response, 'id="id_override_membership_number_helptext"')
        self.assertContains(response, "Large images are reduced automatically")

    def test_group_add_member_has_the_same_identification_experience(self):
        unit = StructureUnit.objects.create(
            organisation=self.alpha, name="Volta Region Farmers",
            unit_type=StructureUnit.Type.GROUP,
        )
        response = self.client.get(reverse("assignment_new_member", args=[unit.pk]))
        self.assertContains(response, "Add new member to Volta Region Farmers")
        self.assertContains(response, "Required when the document type is Other.")
        self.assertContains(
            response,
            "Filled automatically for standard documents; edit if needed. Required for Other.",
        )
        self.assertContains(response, 'class="form-section-wide override-row"')
        self.assertContains(response, "data-upload-preview")
        self.assertContains(response, "/static/js/member_form.js")

    def test_browser_scripts_reduce_images_and_clear_stale_issuer(self):
        base = Path(settings.BASE_DIR, "static", "js")
        member_script = (base / "member_form.js").read_text(encoding="utf-8")
        id_script = (base / "member_id.js").read_text(encoding="utf-8")
        for token in ("MAX_IMAGE_EDGE", "toBlob", "DataTransfer", "Reduced from", "Preparing images"):
            with self.subTest(token=token):
                self.assertIn(token, member_script)
        self.assertIn("isOther && changed", id_script)
        self.assertIn("delete authority.dataset.autoIssuer", id_script)
