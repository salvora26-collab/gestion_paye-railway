from django.db import migrations


def sync_usernames_to_email(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    database = schema_editor.connection.alias
    users = list(User.objects.using(database).values_list("pk", "email", "username"))

    canonical_emails = {}
    for user_id, email, _username in users:
        canonical_email = (email or "").strip().lower()
        if not canonical_email:
            raise RuntimeError(f"User {user_id} has no email; usernames cannot be synchronized.")
        if len(canonical_email) > 150:
            raise RuntimeError(f"User {user_id} has an email too long to use as a username.")
        key = canonical_email.casefold()
        if key in canonical_emails:
            raise RuntimeError(
                f"Users {canonical_emails[key]} and {user_id} have conflicting email addresses."
            )
        canonical_emails[key] = user_id

    reserved_usernames = {username.casefold() for _pk, _email, username in users if username}
    temporary_usernames = {}
    for user_id, _email, _username in users:
        temporary = f"__hrms_email_sync_{user_id}__"
        while temporary.casefold() in reserved_usernames or temporary.casefold() in canonical_emails:
            temporary += "_"
        temporary_usernames[user_id] = temporary
        reserved_usernames.add(temporary.casefold())

    manager = User.objects.using(database)
    for user_id, temporary in temporary_usernames.items():
        manager.filter(pk=user_id).update(username=temporary)
    for user_id, email, _username in users:
        canonical_email = (email or "").strip().lower()
        manager.filter(pk=user_id).update(email=canonical_email, username=canonical_email)


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0026_make_companyleader_user_optional"),
    ]

    operations = [
        migrations.RunPython(sync_usernames_to_email, migrations.RunPython.noop),
    ]
