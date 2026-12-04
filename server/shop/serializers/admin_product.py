from decimal import Decimal

from rest_framework import serializers
from shop.models import Product, ProductVariant, ProductImage, Category

# Stripe's largest single amount in GBP is £999,999.99.
MAX_PRICE = Decimal("999999.99")


def validate_unique_slug(model, value, instance):
    """The write serializers declare ``slug`` themselves (to allow blank =
    auto-generate), which drops DRF's unique validator: without this a
    duplicate slug reached the database and answered 500."""
    if value:
        qs = model.objects.filter(slug=value)
        if instance is not None:
            qs = qs.exclude(pk=instance.pk)
        if qs.exists():
            raise serializers.ValidationError("This slug is already in use.")
    return value


class AdminVariantSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductVariant
        fields = ("id", "name", "sku", "price", "compare_at_price", "stock", "is_active", "order")
        read_only_fields = ("id", "sku")

    def validate_price(self, value):
        # A zero or negative price makes Stripe refuse the whole checkout.
        if value is None or value < Decimal("0.01"):
            raise serializers.ValidationError("Price must be at least £0.01.")
        if value > MAX_PRICE:
            raise serializers.ValidationError(f"Price must be at most £{MAX_PRICE:,}.")
        return value

    def validate_compare_at_price(self, value):
        if value is not None and value < 0:
            raise serializers.ValidationError("Must not be negative.")
        return value


class AdminImageSerializer(serializers.ModelSerializer):
    image = serializers.ImageField()

    class Meta:
        model = ProductImage
        fields = ("id", "image", "alt_text", "is_primary", "order")
        read_only_fields = ("id",)

    def validate_image(self, value):
        from shop.images import validate_and_reencode

        return validate_and_reencode(value)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # DRF's ImageField absolutises against the request Host, but
        # Next.js rewrites rewrite Host to the internal docker name
        # (backend:8000) which the browser can't resolve. Return the
        # relative /media/... path (or pass through absolute S3/Cloudinary).
        if instance.image:
            url = instance.image.url
            data["image"] = url
        return data


class AdminProductListSerializer(serializers.ModelSerializer):
    variant_count = serializers.IntegerField(read_only=True)
    category_names = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = ("id", "name", "slug", "is_active", "is_featured", "variant_count", "category_names", "created_at")

    def get_category_names(self, obj):
        # Read from the prefetched M2M cache — no extra query.
        return [c.name for c in obj.categories.all()]


class AdminProductWriteSerializer(serializers.ModelSerializer):
    slug = serializers.SlugField(required=False, allow_blank=True, max_length=320)

    class Meta:
        model = Product
        fields = ("id", "name", "slug", "description", "categories", "is_active", "is_featured")
        read_only_fields = ("id",)

    def validate_slug(self, value):
        return validate_unique_slug(Product, value, self.instance)


class AdminProductDetailSerializer(serializers.ModelSerializer):
    variants = AdminVariantSerializer(many=True, read_only=True)
    images = AdminImageSerializer(many=True, read_only=True)
    categories = serializers.PrimaryKeyRelatedField(many=True, queryset=Category.objects.all())

    class Meta:
        model = Product
        fields = ("id", "name", "slug", "description", "categories", "is_active", "is_featured", "variants", "images", "created_at", "updated_at")
