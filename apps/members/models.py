import uuid
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone

# Inherit from OrganisationOwnedModel to automatically link data to an organisation.
from apps.organisations.models import OrganisationOwnedModel

from .history_display import format_changes
from .identification import mask_number, normalize
from .names import validate_person_name
from .phones import validate_ghana_phone


# ==============================================================================
# FILE PATH HELPERS
# = : These functions determine where files are stored on the server.
# ==============================================================================
def member_photo_path(instance, filename):
    """Stores farmer photo in: media/organisations/<org_id>/members/<member_id>/photo.<ext>"""
    suffix = Path(filename).suffix.lower()
    return f"organisations/{instance.organisation_id}/members/{instance.pk}/photo{suffix}"


def member_id_photo_path(instance, filename):
    """Stores farmer ID photos in: media/organisations/<org_id>/members/<member_id>/id_photo.<ext>"""
    suffix = Path(filename).suffix.lower()
    return f"organisations/{instance.organisation_id}/members/{instance.pk}/id_photo{suffix}"


def member_id_front_path(instance, filename):
    suffix = Path(filename).suffix.lower()
    return f"organisations/{instance.organisation_id}/members/{instance.pk}/id_front{suffix}"


def member_id_back_path(instance, filename):
    suffix = Path(filename).suffix.lower()
    return f"organisations/{instance.organisation_id}/members/{instance.pk}/id_back{suffix}"


def member_document_path(instance, filename):
    """Stores documents in: media/organisations/<org_id>/members/<member_id>/documents/<doc_id>.<ext>"""
    suffix = Path(filename).suffix.lower()
    return f"organisations/{instance.organisation_id}/members/{instance.member_id}/documents/{instance.pk}{suffix}"


# ==============================================================================
# MEMBER MODEL
# = : Represents the core "Farmer" entity in the system.
# ==============================================================================
class Member(OrganisationOwnedModel):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"
        SUSPENDED = "suspended", "Suspended"
        DECEASED = "deceased", "Deceased"
        ARCHIVED = "archived", "Archived"

    class IDType(models.TextChoices):
        GHANA_CARD = "ghana_card", "Ghana Card"
        VOTER_ID = "voter_id", "Voter ID"
        VOTER_ID_LEGACY = "voter_id_legacy", "Voter ID (legacy)"
        NHIS = "nhis", "NHIS"
        PASSPORT = "passport", "Passport"
        DRIVERS_LICENCE = "drivers_licence", "Driver's Licence"
        OTHER = "other", "Other"

    class IDVerificationStatus(models.TextChoices):
        UNVERIFIED = "unverified", "Unverified"
        PENDING = "pending", "Pending review"
        VERIFIED = "verified", "Verified"
        REJECTED = "rejected", "Rejected"

    # Using UUIDs (Universally Unique Identifiers) instead of standard sequential integers
    # makes the IDs harder to guess, increasing security.
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    phone = models.CharField(max_length=30, blank=True)

    # Unique identifier for the cooperative/organisation.
    membership_number = models.CharField(max_length=80)

    # ID card verification (Phase 1). ``id_number`` keeps the display value for
    # backwards compatibility; the three fields below preserve the original,
    # canonical and formatted values separately.
    id_type = models.CharField(max_length=20, choices=IDType.choices, blank=True)
    id_number = models.CharField(max_length=100, blank=True)
    id_number_raw = models.CharField(max_length=100, blank=True)
    id_number_normalized = models.CharField(max_length=100, blank=True)
    id_number_display = models.CharField(max_length=160, blank=True)
    id_document_name = models.CharField(max_length=120, blank=True)
    id_issuing_authority = models.CharField(max_length=120, blank=True)
    id_front = models.ImageField(upload_to=member_id_front_path, blank=True)
    id_back = models.ImageField(upload_to=member_id_back_path, blank=True)
    id_verification_status = models.CharField(
        max_length=16, choices=IDVerificationStatus.choices,
        default=IDVerificationStatus.UNVERIFIED,
    )
    id_verified_at = models.DateTimeField(null=True, blank=True)

    # Next of Kin / Succession management (Phase 1).
    nok_first_name = models.CharField("Next Of Kin (Nok) first name", max_length=100, blank=True)
    nok_last_name = models.CharField(max_length=100, blank=True)
    nok_relationship = models.CharField(max_length=100, blank=True)
    nok_phone = models.CharField(max_length=30, blank=True)
    nok_address = models.CharField(max_length=255, blank=True)

    location = models.CharField(max_length=255, blank=True)
    photo = models.ImageField(upload_to=member_photo_path, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)

    # Tracking who created/last edited this member record.
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="members_created")
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="members_updated")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["first_name", "last_name", "membership_number"]

        # Ensures membership numbers are unique within a specific organisation.
        constraints = [
            models.UniqueConstraint(
                "organisation",
                Lower("membership_number"),
                name="unique_org_membership_number_ci",
                violation_error_message="This membership number already exists in this organisation.",
            ),
            # Blank values are excluded so members without identification data
            # do not collide with one another.
            models.UniqueConstraint(
                "organisation", "id_type", "id_number_normalized", "id_issuing_authority",
                name="unique_org_identification_number",
                condition=~Q(id_number_normalized=""),
                violation_error_message="This identification number is already registered.",
            ),
        ]

        # Database indexes for faster searching/filtering by status or name.
        indexes = [
            models.Index(fields=["organisation", "status"]),
            models.Index(fields=["organisation", "last_name", "first_name"]),
            models.Index(fields=["organisation", "id_number_normalized"]),
        ]

    # Fields that should have whitespace automatically trimmed by our custom clean method.
    TRIMMED_FIELDS = (
        "membership_number", "phone", "id_number", "id_number_raw",
        "id_number_normalized", "id_number_display", "id_document_name",
        "id_issuing_authority", "nok_phone",
    )

    def clean_fields(self, exclude=None):
        """
        Custom validation to trim whitespace and ensure required fields are filled.
        This runs before saving to the database.
        """
        exclude = set(exclude or ())
        for name in self.TRIMMED_FIELDS:
            if name not in exclude:
                setattr(self, name, (getattr(self, name) or "").strip())

        errors = {}
        if "membership_number" not in exclude and not self.membership_number:
            errors["membership_number"] = ["Membership number is required."]
            exclude.add("membership_number")

        try:
            super().clean_fields(exclude=exclude)
        except ValidationError as exc:
            errors = exc.update_error_dict(errors)

        for field, label in (("first_name", "First name"), ("last_name", "Last name")):
            if field not in exclude:
                try:
                    setattr(self, field, validate_person_name(getattr(self, field), label))
                except ValidationError as exc:
                    errors[field] = exc.messages
        for field, label in (("phone", "Phone number"), ("nok_phone", "Next of kin phone")):
            if field not in exclude:
                try:
                    validate_ghana_phone(getattr(self, field), label=label)
                except ValidationError as exc:
                    errors[field] = exc.messages

        if errors:
            raise ValidationError(errors)

    def clean(self):
        """Revalidate identification data even when it comes from imports."""
        super().clean()
        errors = {}
        if self.id_number_raw:
            try:
                result = normalize(self.id_type, self.id_number_raw)
            except ValidationError as exc:
                errors["id_number"] = exc.messages
            else:
                self.id_number_normalized = result.normalized
                self.id_number_display = result.display
                self.id_number = result.display
        elif self.id_type == self.IDType.OTHER and not self.id_document_name and (
            self.id_number_normalized or self.id_number or self.id_front or self.id_back
        ):
            errors["id_document_name"] = ["Enter the name of this identification document."]

        if self.id_number_normalized and self.organisation_id:
            duplicate = Member.objects.for_organisation(self.organisation_id).filter(
                id_number_normalized__iexact=self.id_number_normalized,
                id_type=self.id_type,
                id_issuing_authority__iexact=self.id_issuing_authority,
            ).exclude(pk=self.pk).exists()
            if duplicate:
                errors["id_number"] = ["This identification number is already registered."]

        if self.id_verification_status == self.IDVerificationStatus.VERIFIED:
            if self.id_verified_at is None:
                self.id_verified_at = timezone.now()
        else:
            self.id_verified_at = None
        if errors:
            raise ValidationError(errors)

    @property
    def masked_id_number(self):
        """Partial identifier for ordinary member listings."""
        return mask_number(self.id_number_display or self.id_number_normalized or self.id_number)

    @property
    def full_name(self):
        """Helper to combine names."""
        return f"{self.first_name} {self.last_name}".strip()

    def __str__(self):
        return f"{self.full_name} ({self.membership_number})"


# ==============================================================================
# MEMBER DOCUMENT MODEL
# = : Allows storing multiple files (e.g., ID photos, agreements) per Member.
# ==============================================================================
class MemberDocument(OrganisationOwnedModel):
    class DocumentType(models.TextChoices):
        VOTER_ID = "voter_id", "Voter ID"
        NHIS = "nhis", "NHIS"
        GHANA_CARD = "ghana_card", "Ghana Card"
        OTHER = "other", "Other document"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    member = models.ForeignKey(Member, on_delete=models.CASCADE, related_name="documents")
    title = models.CharField(max_length=160)
    document_type = models.CharField(max_length=20, choices=DocumentType.choices, default=DocumentType.OTHER)
    file = models.FileField(upload_to=member_document_path)

    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="member_documents_uploaded")
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-uploaded_at"]
        indexes = [models.Index(fields=["organisation", "member"])]

    def clean(self):
        """Ensure document belongs to the same organisation as the member."""
        if self.member_id and self.organisation_id and self.member.organisation_id != self.organisation_id:
            raise ValidationError("Document and member must belong to the same organisation.")

    def __str__(self):
        return self.title


# ==============================================================================
# MEMBER HISTORY MODEL
# = : An 'audit log' for every change made to a Member record.
# ==============================================================================
class MemberHistory(OrganisationOwnedModel):
    class Action(models.TextChoices):
        CREATED = "created", "Created"
        UPDATED = "updated", "Updated"
        DOCUMENT_ADDED = "document_added", "Document added"
        DOCUMENT_DOWNLOADED = "document_downloaded", "Document downloaded"
        ID_VERIFICATION = "id_verification", "ID Verification"
        ID_IMAGE_VIEWED = "id_image_viewed", "ID image viewed"
        ID_VERIFICATION_REVIEWED = "id_verification_reviewed", "ID verification reviewed"
        IMPORTED = "imported", "Imported"
        ARCHIVED = "archived", "Archived"
        RESTORED = "restored", "Restored"

    member = models.ForeignKey(Member, on_delete=models.CASCADE, related_name="history")
    action = models.CharField(max_length=24, choices=Action.choices)

    # Stores the specific changes (e.g., {"phone": ["old", "new"]}) in JSON format.
    changes = models.JSONField(default=dict, blank=True)

    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="member_history_actions")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["organisation", "member", "created_at"])]

    def clean(self):
        """Ensure history record belongs to the same organisation as the member."""
        if self.member_id and self.organisation_id and self.member.organisation_id != self.organisation_id:
            raise ValidationError("History and member must belong to the same organisation.")

    @property
    def change_summary(self):
        """Stored changes as labelled, plain-English lines for the member profile."""
        return format_changes(self.changes)
