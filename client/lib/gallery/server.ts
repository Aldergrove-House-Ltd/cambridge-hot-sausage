/**
 * Server-side fetcher for the homepage carousel. Staff manage the photos in
 * the admin (Website → Homepage photos); the backend returns the first 20
 * visible ones, in order.
 */

import type { GalleryPhoto } from "@/types/gallery";
import { internalApiHeaders } from "@/lib/api";

const INTERNAL_API_URL = process.env.INTERNAL_API_URL || "http://localhost:8000";

// The photos the gallery starts with (the same list as
// server/gallery/migrations/0002_starter_photos.py). Used only when the
// backend can't be reached, e.g. while the Docker image is being built, so the
// carousel is never empty because of an outage.
const STARTER: [name: string, width: number, height: number, alt: string][] = [
  ["barrow-today", 1206, 1155, "Our Victorian-style barrow, ready for the lunchtime rush"],
  ["early-days-vendors", 1206, 843, "Serving hot dogs in straw boaters in the early days"],
  ["father-and-daughter", 1600, 1067, "A father and daughter sharing hot dogs at the barrow"],
  ["mustard-and-ketchup", 1200, 1600, "Mustard and ketchup going on a fresh hot dog"],
  ["early-days-queue", 1206, 978, "A queue at our original striped stall"],
  ["vendor-in-boater", 1200, 1600, "One of our vendors in his boater and bow tie"],
  ["family-at-40th", 1200, 1600, "A family stopping by during our 40th birthday celebrations"],
  ["sausages-and-onions", 1206, 891, "Sausages and onions sizzling on the griddle"],
  ["original-barrow", 1168, 796, "Where it started: the original barrow"],
  ["lunchtime-bite", 1200, 1600, "Lunchtime in town: the first bite"],
  ["barrow-by-the-church", 1206, 1541, "The barrow beside one of Cambridge's old churches"],
  ["40th-napkin", 1200, 1600, "A hot dog on our 40th-anniversary napkin"],
  ["street-in-the-eighties", 1206, 1034, "Hot dogs on a Cambridge street in the eighties"],
  ["skeleton-mascot", 1200, 1600, "Young customers waving next to our boater-wearing skeleton"],
  ["preparing-a-hot-dog", 1200, 1600, "A hot dog being made to order"],
  ["young-fan-in-apron", 1200, 1600, "A young fan in a Hot Sausage Company apron"],
  ["tongs-and-smiles", 612, 816, "All smiles behind the barrow, tongs in hand"],
  ["customers-at-the-barrow", 1200, 1600, "Customers gathering at the barrow"],
  ["40-years-photo-board", 1200, 1600, "Our 40 Years Hot photo board: the original, still the best"],
  ["chess-and-hot-dogs", 1200, 1600, "Chess, noughts and crosses and a hot dog"],
];

const STARTER_PHOTOS: GalleryPhoto[] = STARTER.map(([name, width, height, alt], i) => ({
  id: i + 1,
  src: `/img/moments/${name}.webp`,
  alt,
  width,
  height,
}));

export async function getGalleryPhotos(): Promise<GalleryPhoto[]> {
  try {
    const res = await fetch(`${INTERNAL_API_URL}/api/v1/gallery/photos`, { headers: internalApiHeaders() });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    // An empty list is a choice (every photo hidden), not an outage.
    return (await res.json()) as GalleryPhoto[];
  } catch {
    return STARTER_PHOTOS;
  }
}
