"""accounts – AppUser (custom user model) and the abstract AuditMixin.

Source of truth: Lucidchart page "FishFactory ERP – Version 1 (Revised)".

Project settings (outside this phase) must declare:  AUTH_USER_MODEL = "accounts.AppUser"
"""
from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models


class AppUserManager(BaseUserManager):
    """Minimal manager required by Django for a custom user model."""

    use_in_migrations = True

    def create_user(self, username, full_name, password=None, **extra_fields):
        if not username:
            raise ValueError("The username must be set.")
        extra_fields.setdefault("is_active", True)
        user = self.model(username=username, full_name=full_name, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user


class AppUser(AbstractBaseUser):
    """ERD entity AppUser.

    ERD fields: id, username (AK), full_name, is_active.
    Django authentication fields inherited from AbstractBaseUser (not in the ERD):
    password, last_login.  PermissionsMixin / is_staff are intentionally NOT added.
    """

    id = models.BigAutoField(primary_key=True)
    username = models.CharField(verbose_name="اسم المستخدم", max_length=150, unique=True)
    full_name = models.CharField(verbose_name="الاسم الكامل", max_length=200)
    is_active = models.BooleanField(verbose_name="نشط")

    objects = AppUserManager()

    USERNAME_FIELD = "username"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        verbose_name = "مستخدم"
        verbose_name_plural = "المستخدمون"

    def __str__(self):
        return self.username


class AuditMixin(models.Model):
    """Approved audit fields: created_at / updated_at / created_by.

    The ERD documents these as inherited by transactional models and "not drawn".
    """

    created_at = models.DateTimeField(verbose_name="تاريخ الإنشاء", auto_now_add=True)
    updated_at = models.DateTimeField(verbose_name="تاريخ آخر تعديل", auto_now=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="أنشئ بواسطة",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="%(app_label)s_%(class)s_created",
    )

    class Meta:
        abstract = True