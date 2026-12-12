
from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models


class AppUserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, username, full_name, password=None, **extra_fields):
        if not username:
            raise ValueError("The username must be set.")
        if not full_name:
            raise ValueError("The full name must be set.")

        extra_fields.setdefault("is_active", True)

        user = self.model(
            username=username,
            full_name=full_name,
            **extra_fields
        )
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, username, full_name, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)

        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")

        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")

        return self.create_user(
            username=username,
            full_name=full_name,
            password=password,
            **extra_fields
        )


class AppUser(AbstractBaseUser, PermissionsMixin):
    id = models.BigAutoField(primary_key=True)
    username = models.CharField(
        verbose_name="اسم المستخدم",
        max_length=150,
        unique=True
    )
    full_name = models.CharField(
        verbose_name="الاسم الكامل",
        max_length=200
    )
    is_active = models.BooleanField(verbose_name="نشط", default=True)
    is_staff = models.BooleanField(verbose_name="دخول لوحة الإدارة", default=False)

    objects = AppUserManager()

    USERNAME_FIELD = "username"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        verbose_name = "مستخدم"
        verbose_name_plural = "المستخدمون"

    def __str__(self):
        return self.username
class AuditMixin(models.Model):
    created_at = models.DateTimeField(
        verbose_name="تاريخ الإنشاء",
        auto_now_add=True
    )
    updated_at = models.DateTimeField(
        verbose_name="تاريخ آخر تعديل",
        auto_now=True
    )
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