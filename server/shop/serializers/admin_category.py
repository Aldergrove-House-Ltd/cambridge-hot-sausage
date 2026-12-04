from rest_framework import serializers
from shop.models import Category


class AdminCategorySerializer(serializers.ModelSerializer):
    children = serializers.SerializerMethodField()
    product_count = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = ("id", "name", "slug", "description", "image", "parent", "is_active", "order", "children", "product_count")

    def get_children(self, obj):
        return AdminCategorySerializer(obj.get_children(), many=True).data

    def get_product_count(self, obj):
        from shop.models import Product
        descendant_ids = obj.get_descendants(include_self=True).values("id")
        return (
            Product.objects
            .filter(categories__in=descendant_ids)
            .distinct()
            .count()
        )


class AdminCategoryWriteSerializer(serializers.ModelSerializer):
    slug = serializers.SlugField(required=False, allow_blank=True, max_length=220)

    def validate_slug(self, value):
        from shop.serializers.admin_product import validate_unique_slug

        return validate_unique_slug(Category, value, self.instance)

    def validate_image(self, value):
        if not value:
            return value
        from shop.images import validate_and_reencode

        return validate_and_reencode(value)

    class Meta:
        model = Category
        fields = ("id", "name", "slug", "description", "image", "parent", "is_active", "order")
        read_only_fields = ("id",)
