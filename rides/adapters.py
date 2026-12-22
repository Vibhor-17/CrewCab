from allauth.core.exceptions import ImmediateHttpResponse
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from django.contrib import messages
from django.shortcuts import redirect


class BitsSocialAccountAdapter(DefaultSocialAccountAdapter):
    ALLOWED_DOMAIN = "@pilani.bits-pilani.ac.in"

    def pre_social_login(self, request, sociallogin):
        email = (sociallogin.user.email or "").strip().lower()
        if not email.endswith(self.ALLOWED_DOMAIN):
            messages.error(request, "Only @pilani.bits-pilani.ac.in accounts are allowed.")
            raise ImmediateHttpResponse(redirect("login"))