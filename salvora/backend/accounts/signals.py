from django.db import transaction
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from .models import Company


@receiver(pre_save, sender=Company)
def remember_previous_company_logo(sender, instance, **kwargs):
    if instance.pk:
        instance._previous_logo_name = sender._base_manager.filter(pk=instance.pk).values_list(
            "logo", flat=True,
        ).first()
    else:
        instance._previous_logo_name = None


def schedule_logo_deletion(company, logo_name):
    if not logo_name:
        return

    storage = company._meta.get_field("logo").storage

    def delete_if_unused():
        if not Company._base_manager.filter(logo=logo_name).exists():
            storage.delete(logo_name)

    transaction.on_commit(delete_if_unused)


@receiver(post_save, sender=Company)
def delete_replaced_company_logo(sender, instance, **kwargs):
    previous_logo_name = getattr(instance, "_previous_logo_name", None)
    current_logo_name = instance.logo.name if instance.logo else None
    if previous_logo_name and previous_logo_name != current_logo_name:
        schedule_logo_deletion(instance, previous_logo_name)


@receiver(post_delete, sender=Company)
def delete_company_logo(sender, instance, **kwargs):
    schedule_logo_deletion(instance, instance.logo.name if instance.logo else None)
