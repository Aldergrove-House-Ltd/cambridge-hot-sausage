"use client";

import { Fragment, useRef, useState, type DragEvent, type ReactNode } from "react";
import Image from "next/image";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ArrowLeft, ArrowRight, Eye, EyeOff, ImagePlus, Trash2, Upload } from "lucide-react";
import { adminFetch } from "@/lib/admin/api";
import { adminKeys } from "@/lib/admin/query-keys";

/** How many visible photos the homepage shows (HOMEPAGE_LIMIT in server/gallery/models.py). */
const HOMEPAGE_LIMIT = 20;
/** The backend's upload limit (MAX_UPLOAD_BYTES in server/gallery/images.py). */
const MAX_UPLOAD_MB = 20;
const REORDER_KEY = ["admin", "gallery", "reorder"] as const;

interface AdminPhoto {
  id: number;
  src: string;
  alt_text: string;
  width: number;
  height: number;
  order: number;
  is_visible: boolean;
  created_at: string;
}

type PhotoChanges = Partial<Pick<AdminPhoto, "alt_text" | "is_visible">>;

/** Pulls the backend's own message out of adminFetch's "API 400: {json}" errors. */
function errorMessage(error: unknown, fallback: string): string {
  const body = /^API \d+: ([\s\S]*)$/.exec(error instanceof Error ? error.message : "")?.[1];
  if (body) {
    try {
      const first = Object.values(JSON.parse(body) as Record<string, unknown>).flat()[0];
      if (typeof first === "string") return first;
    } catch {
      // Not JSON (a proxy error page, say): use the fallback.
    }
  }
  return fallback;
}

export default function GalleryPage() {
  const queryClient = useQueryClient();
  const fileInput = useRef<HTMLInputElement>(null);
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const [dragging, setDragging] = useState(false);

  const { data: photos, isLoading } = useQuery({
    queryKey: adminKeys.gallery(),
    queryFn: () => adminFetch<AdminPhoto[]>("/admin/gallery"),
  });

  const setPhotos = (change: (list: AdminPhoto[]) => AdminPhoto[]) =>
    queryClient.setQueryData<AdminPhoto[]>(adminKeys.gallery(), (list) => list && change(list));

  const update = useMutation({
    mutationFn: ({ id, changes }: { id: number; changes: PhotoChanges }) =>
      adminFetch<AdminPhoto>(`/admin/gallery/${id}`, { method: "PATCH", body: JSON.stringify(changes) }),
    onSuccess: (photo, { changes }) => {
      setPhotos((list) => list.map((p) => (p.id === photo.id ? photo : p)));
      if (changes.is_visible === undefined) toast.success("Caption saved");
      else toast.success(photo.is_visible ? "Photo shown" : "Photo hidden");
    },
    onError: (error) => toast.error(errorMessage(error, "Couldn't save that change")),
  });

  const remove = useMutation({
    mutationFn: (id: number) => adminFetch<null>(`/admin/gallery/${id}`, { method: "DELETE" }),
    onSuccess: (_, id) => {
      setPhotos((list) => list.filter((p) => p.id !== id));
      toast.success("Photo deleted");
    },
    onError: () => toast.error("Couldn't delete the photo"),
  });

  const reorder = useMutation({
    mutationKey: REORDER_KEY,
    mutationFn: (ids: number[]) =>
      adminFetch<AdminPhoto[]>("/admin/gallery/reorder", { method: "POST", body: JSON.stringify({ ids }) }),
    // Move the card straight away; the refetch afterwards confirms it.
    onMutate: async (ids) => {
      await queryClient.cancelQueries({ queryKey: adminKeys.gallery() });
      const previous = queryClient.getQueryData<AdminPhoto[]>(adminKeys.gallery());
      setPhotos((list) => {
        const byId = new Map(list.map((p) => [p.id, p]));
        return ids.flatMap((id) => byId.get(id) ?? []);
      });
      return { previous };
    },
    onError: (_error, _ids, context) => {
      if (context?.previous) queryClient.setQueryData(adminKeys.gallery(), context.previous);
      toast.error("Couldn't change the order");
    },
    onSettled: () => {
      // After several quick moves, refetch only once the last one has landed.
      if (queryClient.isMutating({ mutationKey: REORDER_KEY }) === 1) {
        queryClient.invalidateQueries({ queryKey: adminKeys.gallery() });
      }
    },
  });

  function move(index: number, step: -1 | 1) {
    if (!photos) return;
    const ids = photos.map((p) => p.id);
    const target = index + step;
    if (target < 0 || target >= ids.length) return;
    [ids[index], ids[target]] = [ids[target], ids[index]];
    reorder.mutate(ids);
  }

  async function upload(files: File[]) {
    if (progress) return;
    const accepted = files.filter((file) => {
      if (/\.hei[cf]$/i.test(file.name) || /^image\/hei[cf]/.test(file.type)) {
        toast.error(`${file.name}: HEIC photos aren't supported. Export it as a JPEG first, or upload it straight from your iPhone.`);
        return false;
      }
      if (!file.type.startsWith("image/")) {
        toast.error(`${file.name} isn't a photo`);
        return false;
      }
      if (file.size > MAX_UPLOAD_MB * 1024 * 1024) {
        toast.error(`${file.name} is too large (max ${MAX_UPLOAD_MB} MB)`);
        return false;
      }
      return true;
    });
    if (accepted.length === 0) return;

    setProgress({ done: 0, total: accepted.length });
    let added = 0;
    // Each upload goes to the front, so send them last-first: they end up in
    // the order they were chosen.
    for (const file of [...accepted].reverse()) {
      const body = new FormData();
      body.append("image", file);
      try {
        await adminFetch("/admin/gallery", { method: "POST", body });
        added += 1;
      } catch (error) {
        toast.error(`${file.name}: ${errorMessage(error, "upload failed")}`);
      }
      setProgress((p) => p && { ...p, done: p.done + 1 });
    }
    setProgress(null);
    await queryClient.invalidateQueries({ queryKey: adminKeys.gallery() });
    if (added) toast.success(added === 1 ? "Photo added" : `${added} photos added`);
  }

  function handleDrop(event: DragEvent) {
    event.preventDefault();
    setDragging(false);
    upload(Array.from(event.dataTransfer.files));
  }

  const visible = photos?.filter((p) => p.is_visible) ?? [];
  const rank = new Map(visible.map((p, i) => [p.id, i + 1]));
  const firstNotShown = visible[HOMEPAGE_LIMIT]?.id;
  const hiddenCount = (photos?.length ?? 0) - visible.length;

  return (
    <div>
      <h1 className="text-2xl font-bold text-gray-900">Homepage photos</h1>
      <p className="mt-1 max-w-2xl text-sm text-gray-500">
        These photos make up the carousel on the homepage. The first {HOMEPAGE_LIMIT} visible photos are shown,
        in this order, and new uploads go to the front. Changes appear on the site within a couple of minutes.
      </p>

      {/* Upload: click or drop files */}
      <div
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false); }}
        onDrop={handleDrop}
        className={`mt-6 flex flex-col items-center justify-center gap-3 rounded-xl border-2 border-dashed px-6 py-8 text-center transition-colors ${
          dragging ? "border-[#5A1F1F] bg-[#5A1F1F]/5" : "border-gray-200 bg-white"
        }`}
      >
        {progress ? (
          <>
            <div className="h-8 w-8 animate-spin rounded-full border-2 border-[#5A1F1F]/20 border-t-[#5A1F1F]" />
            <p className="text-sm font-medium text-gray-700">
              Uploading {Math.min(progress.done + 1, progress.total)} of {progress.total}…
            </p>
          </>
        ) : (
          <>
            <ImagePlus size={28} className="text-gray-300" />
            <p className="hidden text-sm text-gray-500 sm:block">Drag photos here, or</p>
            <button
              type="button"
              onClick={() => fileInput.current?.click()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#5A1F1F] px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-[#4a1919]"
            >
              <Upload size={16} /> Choose photos
            </button>
            <p className="text-xs text-gray-400">
              JPEG, PNG or WebP, up to {MAX_UPLOAD_MB} MB each. Big photos are resized automatically.
            </p>
          </>
        )}
        <input
          ref={fileInput}
          type="file"
          accept="image/*"
          multiple
          className="hidden"
          onChange={(e) => { upload(Array.from(e.target.files ?? [])); e.target.value = ""; }}
        />
      </div>

      {isLoading ? (
        <div className="py-12 text-center text-gray-400">Loading...</div>
      ) : !photos || photos.length === 0 ? (
        <div className="py-12 text-center text-gray-400">
          No photos yet. The carousel stays off the homepage until you add some.
        </div>
      ) : (
        <>
          <p className="mt-6 text-sm text-gray-500">
            <span className="font-semibold text-gray-800">{Math.min(visible.length, HOMEPAGE_LIMIT)}</span> of{" "}
            {HOMEPAGE_LIMIT} on the homepage
            {hiddenCount > 0 && <> · {hiddenCount} hidden</>}
            {visible.length > HOMEPAGE_LIMIT && <> · {visible.length - HOMEPAGE_LIMIT} not shown</>}
          </p>
          <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
            {photos.map((photo, index) => (
              <Fragment key={photo.id}>
                {photo.id === firstNotShown && (
                  <div className="col-span-full flex items-center gap-3 py-2 text-xs font-semibold text-amber-700">
                    <span className="h-px flex-1 bg-amber-200" />
                    Not on the homepage: only the first {HOMEPAGE_LIMIT} visible photos are shown
                    <span className="h-px flex-1 bg-amber-200" />
                  </div>
                )}
                <PhotoCard
                  photo={photo}
                  position={rank.get(photo.id)}
                  isFirst={index === 0}
                  isLast={index === photos.length - 1}
                  onMove={(step) => move(index, step)}
                  onChange={(changes) => update.mutate({ id: photo.id, changes })}
                  onDelete={() => {
                    if (confirm("Delete this photo? This can't be undone.")) remove.mutate(photo.id);
                  }}
                />
              </Fragment>
            ))}
          </div>
        </>
      )}
    </div>
  );
}

function PhotoCard({
  photo,
  position,
  isFirst,
  isLast,
  onMove,
  onChange,
  onDelete,
}: {
  photo: AdminPhoto;
  /** Place among the visible photos, from 1; undefined when hidden. */
  position: number | undefined;
  isFirst: boolean;
  isLast: boolean;
  onMove: (step: -1 | 1) => void;
  onChange: (changes: PhotoChanges) => void;
  onDelete: () => void;
}) {
  const shown = position !== undefined && position <= HOMEPAGE_LIMIT;
  const badge = !photo.is_visible
    ? { text: "Hidden", className: "bg-gray-700/80 text-white" }
    : shown
      ? { text: `#${position}`, className: "bg-[#ECD691] text-[#5A1F1F]" }
      : { text: "Not shown", className: "bg-amber-100 text-amber-800" };

  return (
    <div
      className={`flex flex-col overflow-hidden rounded-xl border bg-white shadow-sm ${
        shown ? "border-gray-100" : "border-dashed border-gray-300"
      }`}
    >
      <div className="relative aspect-square bg-gray-50">
        <Image
          src={photo.src}
          alt={photo.alt_text}
          fill
          sizes="(min-width: 1280px) 18vw, (min-width: 1024px) 22vw, (min-width: 640px) 30vw, 48vw"
          className={`object-cover transition-opacity ${photo.is_visible ? "" : "opacity-40 grayscale"}`}
        />
        <span className={`absolute left-2 top-2 rounded-full px-2 py-0.5 text-[10px] font-bold ${badge.className}`}>
          {badge.text}
        </span>
      </div>
      <div className="flex flex-1 flex-col gap-2 p-2">
        <textarea
          // Remount when the saved caption changes, so the field shows it.
          key={photo.alt_text}
          defaultValue={photo.alt_text}
          rows={2}
          maxLength={200}
          placeholder="Add a caption"
          aria-label="Caption"
          title="Shown when visitors hover over the photo, and read out by screen readers"
          onBlur={(e) => {
            const value = e.target.value.replace(/\s+/g, " ").trim();
            if (value !== photo.alt_text) onChange({ alt_text: value });
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              e.currentTarget.blur();
            }
            if (e.key === "Escape") {
              e.currentTarget.value = photo.alt_text;
              e.currentTarget.blur();
            }
          }}
          // Grows to fit the caption where supported; two lines elsewhere.
          className="field-sizing-content min-h-[3.25rem] w-full resize-none rounded-lg border border-gray-200 px-2.5 py-1.5 text-xs leading-snug placeholder:text-gray-400 focus:border-[#5A1F1F] focus:outline-none focus:ring-4 focus:ring-[#5A1F1F]/10"
        />
        <div className="flex items-center gap-1">
          <IconButton label="Move earlier" onClick={() => onMove(-1)} disabled={isFirst}>
            <ArrowLeft size={14} />
          </IconButton>
          <IconButton label="Move later" onClick={() => onMove(1)} disabled={isLast}>
            <ArrowRight size={14} />
          </IconButton>
          <IconButton
            label={photo.is_visible ? "Hide photo" : "Show photo"}
            onClick={() => onChange({ is_visible: !photo.is_visible })}
          >
            {photo.is_visible ? <EyeOff size={14} /> : <Eye size={14} />}
          </IconButton>
          <span className="flex-1" />
          <IconButton label="Delete photo" onClick={onDelete} danger>
            <Trash2 size={14} />
          </IconButton>
        </div>
      </div>
    </div>
  );
}

function IconButton({
  label,
  onClick,
  disabled,
  danger,
  children,
}: {
  label: string;
  onClick: () => void;
  disabled?: boolean;
  danger?: boolean;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-label={label}
      title={label}
      className={`inline-flex h-8 w-8 items-center justify-center rounded-lg border border-gray-200 text-gray-500 transition-colors disabled:cursor-not-allowed disabled:opacity-30 ${
        danger ? "hover:border-red-200 hover:bg-red-50 hover:text-red-600" : "hover:bg-gray-50 hover:text-[#5A1F1F]"
      }`}
    >
      {children}
    </button>
  );
}
