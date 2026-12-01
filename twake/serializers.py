"""Serializers of the twake routes."""

import datetime

from django.conf import settings

from rest_framework import serializers

from core.choices import RoleChoices

from .models import Grant, SourceKind


class MillisecondDateTimeField(serializers.DateTimeField):
    """RFC 3339 in UTC to the millisecond, the form the side service compares."""

    def to_representation(self, value):
        if value is None:
            return None
        return (
            value.astimezone(datetime.timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )


class PlacementSerializer(serializers.Serializer):
    """Where Drive wants the pointer of a document created from it."""

    instance = serializers.CharField(max_length=255)
    dir_id = serializers.CharField(max_length=255)


class CreateDocumentSerializer(serializers.Serializer):
    """`POST /api/v1.0/twake/documents/`."""

    title = serializers.CharField(max_length=255, required=False, allow_blank=True)
    placement = PlacementSerializer(required=False)


class GrantSerializer(serializers.ModelSerializer):
    """A group or shared drive sharing of a document."""

    members_as_of = MillisecondDateTimeField(read_only=True)

    class Meta:
        model = Grant
        fields = [
            "id",
            "document",
            "source_kind",
            "source_id",
            "name",
            "member_count",
            "role",
            "organization_id",
            "external_id",
            "owner_instance",
            "members_as_of",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "document", "created_at", "updated_at"]

    def validate_source_kind(self, value):
        if (
            self.instance is None
            and value != SourceKind.GROUP
            and not self.context.get("admin")
        ):
            raise serializers.ValidationError(
                "Only groups are shared from the modal; shared drives follow the "
                "pointer."
            )
        return value

    def validate_role(self, value):
        if value == RoleChoices.OWNER:
            raise serializers.ValidationError("A group cannot own a document.")
        return value


class GroupGrantSerializer(serializers.Serializer):
    """`POST …/grants/` from the modal: a group, named by its organization and
    its LDAP id. Docs computes the rest."""

    source_kind = serializers.ChoiceField(choices=[SourceKind.GROUP])
    organization_id = serializers.CharField(max_length=255)
    external_id = serializers.CharField(max_length=255)
    name = serializers.CharField(max_length=255, required=False, allow_blank=True)
    role = serializers.ChoiceField(
        choices=[r for r in RoleChoices.values if r != RoleChoices.OWNER]
    )

    def validate_external_id(self, value):
        # A segment of the URL of ldap-rest: "." or ".." would be dropped there
        if value.strip() in (".", ".."):
            raise serializers.ValidationError("Not an id of a group.")
        return value


class GrantChangeSerializer(serializers.ModelSerializer):
    """`PATCH …/grants/{id}/` from the modal: the role and the name only."""

    class Meta:
        model = Grant
        fields = ["role", "name"]

    def validate_role(self, value):
        if value == RoleChoices.OWNER:
            raise serializers.ValidationError("A group cannot own a document.")
        return value


class GrantDisplaySerializer(serializers.ModelSerializer):
    """A grant as a person who reads the document by its link sees it: no id
    of the directory."""

    class Meta:
        model = Grant
        fields = ["id", "source_kind", "name", "role", "member_count"]


class ShareByEmailSerializer(serializers.Serializer):
    """`POST /api/v1.0/twake/documents/{id}/accesses/`: a recipient by email."""

    email = serializers.EmailField()
    role = serializers.ChoiceField(choices=RoleChoices.choices)


class EnsureUserSerializer(serializers.Serializer):
    """`POST /twake/users/`: a user known from the Workplace, before any login."""

    sub = serializers.CharField(max_length=255)
    email = serializers.EmailField()
    full_name = serializers.CharField(max_length=255, required=False, allow_blank=True)
    language = serializers.ChoiceField(
        choices=[lang[0] for lang in settings.LANGUAGES], required=False
    )
    workplace_fqdn = serializers.CharField(
        max_length=255, required=False, allow_blank=True
    )
    organization_id = serializers.CharField(
        max_length=255, required=False, allow_blank=True
    )


class UserSettingsSerializer(serializers.Serializer):
    """`PUT /twake/users/settings/`: the common settings of the Workplace."""

    email = serializers.EmailField()
    updated_at = serializers.DateTimeField(required=False)
    language = serializers.ChoiceField(
        choices=[lang[0] for lang in settings.LANGUAGES],
        required=False,
        allow_null=True,
    )
    timezone = serializers.CharField(max_length=64, required=False, allow_null=True)


class EntryPointsSerializer(serializers.Serializer):
    """`POST /twake/entry-points/`: up to a batch of people, a tree or not."""

    people = serializers.ListField(
        child=serializers.CharField(max_length=255), min_length=1, max_length=200
    )
    within = serializers.UUIDField(required=False)


class MemberSerializer(serializers.Serializer):
    """A person of a group or a drive, named by email."""

    email = serializers.EmailField()
    sub = serializers.CharField(max_length=255, required=False, allow_blank=True)
    workplace_fqdn = serializers.CharField(
        max_length=255, required=False, allow_blank=True
    )
    read_only = serializers.BooleanField(required=False, default=False)


class GrantMembersSerializer(serializers.Serializer):
    """`PUT /twake/grants/{id}/members/`: the complete list at a date."""

    as_of = serializers.DateTimeField()
    members = MemberSerializer(many=True)


class SourceMembersSerializer(serializers.Serializer):
    """`POST /twake/grants/members/`: members added or removed at a date, on
    every grant of a source."""

    source_kind = serializers.ChoiceField(choices=SourceKind.choices)
    source_id = serializers.CharField(max_length=255)
    at = serializers.DateTimeField()
    add = MemberSerializer(many=True, required=False)
    remove = MemberSerializer(many=True, required=False)


class ManagedAccessItemSerializer(serializers.Serializer):
    """One member a grant gives access to."""

    email = serializers.EmailField()
    role = serializers.ChoiceField(
        choices=[r for r in RoleChoices.values if r != RoleChoices.OWNER]
    )


class ManagedAccessesSerializer(serializers.Serializer):
    """`PUT /twake/documents/{id}/managed-accesses/`: the wanted state."""

    accesses = ManagedAccessItemSerializer(many=True)


class GrantAsOfSerializer(serializers.Serializer):
    """The date of the event that makes the side service pose a drive grant."""

    as_of = serializers.DateTimeField(required=False)


class ArrivedDriveSerializer(serializers.Serializer):
    """The shared drive a pointer moved into."""

    source_id = serializers.CharField(max_length=255)
    owner_instance = serializers.CharField(max_length=255)
    name = serializers.CharField(max_length=255, required=False, allow_blank=True)
    # The members of the drive, as the stack read them with the move
    members = MemberSerializer(many=True, required=False)
    members_as_of = serializers.DateTimeField(required=False)

    def validate(self, attrs):
        if ("members" in attrs) != ("members_as_of" in attrs):
            raise serializers.ValidationError("members and members_as_of go together.")
        return attrs


def check_author_pair(attrs):
    """The author of a gesture is named by the email and the instance together."""
    for given, missing in (
        ("author_email", "author_instance"),
        ("author_instance", "author_email"),
    ):
        if given in attrs and missing not in attrs:
            raise serializers.ValidationError(
                {missing: [f"This field is required with {given}."]}
            )


class ApplyGestureSerializer(serializers.Serializer):
    """`POST /twake/documents/{id}/gestures/apply/`: a gesture done in Drive, by
    the person with this `sub`. A move names the drive it left and the one it
    arrived in."""

    field = serializers.ChoiceField(choices=["trash", "restore", "title", "move"])
    as_of = serializers.DateTimeField()
    sub = serializers.CharField(max_length=255, required=False)
    title = serializers.CharField(max_length=255, required=False)
    left = serializers.CharField(max_length=255, required=False)
    arrived = ArrivedDriveSerializer(required=False)
    author_email = serializers.CharField(max_length=255, required=False)
    author_instance = serializers.CharField(max_length=255, required=False)

    def validate(self, attrs):
        check_author_pair(attrs)
        named = (
            attrs["field"] == "move"
            or "author_email" in attrs
            or "author_instance" in attrs
        )
        needed = [] if named else ["sub"]
        if attrs["field"] == "title":
            needed.append("title")
        missing = {name: ["This field is required."] for name in needed if name not in attrs}
        if missing:
            raise serializers.ValidationError(missing)
        return attrs


class CopyDocumentSerializer(serializers.Serializer):
    """`POST /twake/documents/{id}/copies/`: the copy of a file copied in Drive."""

    key = serializers.CharField(max_length=255)
    sub = serializers.CharField(max_length=255, required=False)
    author_email = serializers.CharField(max_length=255, required=False)
    author_instance = serializers.CharField(max_length=255, required=False)
    title = serializers.CharField(max_length=255, required=False, allow_blank=True)

    def validate(self, attrs):
        check_author_pair(attrs)
        named = "author_email" in attrs or "author_instance" in attrs
        if "sub" not in attrs and not named:
            raise serializers.ValidationError({"sub": ["This field is required."]})
        return attrs
