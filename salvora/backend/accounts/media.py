from django.urls import reverse


def company_logo_url(company):
    if company and company.logo:
        return reverse("company-logo", kwargs={"pk": company.pk})
    return None
