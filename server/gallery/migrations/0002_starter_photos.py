"""Seed the carousel with the 20 starter photos chosen from the client's archive.

The files ship with the website (client/public/img/moments/), so nothing is
copied into media storage: each row just points at its bundled file. Staff can
hide, reorder or delete these like any uploaded photo. Runs once per database;
if photos already exist, it leaves them alone.
"""

from django.db import migrations

# (file name, width, height, alt text), in carousel order.
STARTER_PHOTOS = [
    ("barrow-today", 1206, 1155, "Our Victorian-style barrow, ready for the lunchtime rush"),
    ("early-days-vendors", 1206, 843, "Serving hot dogs in straw boaters in the early days"),
    ("father-and-daughter", 1600, 1067, "A father and daughter sharing hot dogs at the barrow"),
    ("mustard-and-ketchup", 1200, 1600, "Mustard and ketchup going on a fresh hot dog"),
    ("early-days-queue", 1206, 978, "A queue at our original striped stall"),
    ("vendor-in-boater", 1200, 1600, "One of our vendors in his boater and bow tie"),
    ("family-at-40th", 1200, 1600, "A family stopping by during our 40th birthday celebrations"),
    ("sausages-and-onions", 1206, 891, "Sausages and onions sizzling on the griddle"),
    ("original-barrow", 1168, 796, "Where it started: the original barrow"),
    ("lunchtime-bite", 1200, 1600, "Lunchtime in town: the first bite"),
    ("barrow-by-the-church", 1206, 1541, "The barrow beside one of Cambridge's old churches"),
    ("40th-napkin", 1200, 1600, "A hot dog on our 40th-anniversary napkin"),
    ("street-in-the-eighties", 1206, 1034, "Hot dogs on a Cambridge street in the eighties"),
    ("skeleton-mascot", 1200, 1600, "Young customers waving next to our boater-wearing skeleton"),
    ("preparing-a-hot-dog", 1200, 1600, "A hot dog being made to order"),
    ("young-fan-in-apron", 1200, 1600, "A young fan in a Hot Sausage Company apron"),
    ("tongs-and-smiles", 612, 816, "All smiles behind the barrow, tongs in hand"),
    ("customers-at-the-barrow", 1200, 1600, "Customers gathering at the barrow"),
    ("40-years-photo-board", 1200, 1600, "Our 40 Years Hot photo board: the original, still the best"),
    ("chess-and-hot-dogs", 1200, 1600, "Chess, noughts and crosses and a hot dog"),
]


def seed(apps, schema_editor):
    GalleryPhoto = apps.get_model("gallery", "GalleryPhoto")
    if GalleryPhoto.objects.exists():
        return
    GalleryPhoto.objects.bulk_create(
        GalleryPhoto(
            bundled_src=f"/img/moments/{name}.webp",
            width=width,
            height=height,
            alt_text=alt,
            order=position,
        )
        for position, (name, width, height, alt) in enumerate(STARTER_PHOTOS)
    )


def unseed(apps, schema_editor):
    GalleryPhoto = apps.get_model("gallery", "GalleryPhoto")
    GalleryPhoto.objects.filter(bundled_src__startswith="/img/moments/").delete()


class Migration(migrations.Migration):
    dependencies = [("gallery", "0001_initial")]

    operations = [migrations.RunPython(seed, unseed)]
