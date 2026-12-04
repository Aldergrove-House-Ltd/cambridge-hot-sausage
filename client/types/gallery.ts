/** A homepage carousel photo, as GET /api/v1/gallery/photos returns it. */
export interface GalleryPhoto {
  id: number;
  /** /img/moments/… (bundled starter photo), /media/… (uploaded, local
   * storage) or a signed bucket URL (uploaded, production). */
  src: string;
  /** Caption; may be empty. */
  alt: string;
  width: number;
  height: number;
}
