import { useRef, useState } from 'react';
import { Film, Image as ImageIcon, Music, Trash2, Tv, Upload } from 'lucide-react';
import type { GalleryItem } from '../types';
import { formatDateTime } from '../lib/format';

type GalleryFilter = 'all' | 'image' | 'video' | 'music';

interface GalleryViewProps {
  items: GalleryItem[];
  previewMode: boolean;
  onUpload: (
    file: File,
    meta: { kind: 'image' | 'video' | 'music'; title: string; description: string; tags: string }
  ) => Promise<void>;
  onDelete: (itemId: string) => Promise<void>;
  onShowOnTablet: (item: GalleryItem) => void;
}

const FILTER_TABS: Array<{ id: GalleryFilter; label: string }> = [
  { id: 'all', label: 'All media' },
  { id: 'image', label: 'Pictures' },
  { id: 'video', label: 'Videos' },
  { id: 'music', label: 'Music' },
];

function inferKind(file: File): 'image' | 'video' | 'music' {
  if (file.type.startsWith('video/')) return 'video';
  if (file.type.startsWith('audio/')) return 'music';
  const ext = file.name.split('.').pop()?.toLowerCase() ?? '';
  if (['mp4', 'webm', 'mov', 'm4v', 'ogv'].includes(ext)) return 'video';
  if (['mp3', 'wav', 'm4a', 'ogg', 'flac', 'aac', 'opus'].includes(ext)) return 'music';
  return 'image';
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function GalleryView({
  items,
  previewMode,
  onUpload,
  onDelete,
  onShowOnTablet,
}: GalleryViewProps) {
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [filter, setFilter] = useState<GalleryFilter>('all');
  const [file, setFile] = useState<File | null>(null);
  const [kind, setKind] = useState<'image' | 'video' | 'music'>('image');
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [tags, setTags] = useState('');
  const [uploading, setUploading] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [feedback, setFeedback] = useState('');
  const [error, setError] = useState('');

  const visible = filter === 'all' ? items : items.filter((item) => item.kind === filter);

  function handleFileChange(e: React.ChangeEvent<HTMLInputElement>) {
    const picked = e.target.files?.[0] ?? null;
    setFile(picked);
    setError('');
    if (picked) {
      setKind(inferKind(picked));
      if (!title.trim()) {
        setTitle(picked.name.replace(/\.[^/.]+$/, '').replace(/[_-]+/g, ' '));
      }
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!file) {
      setError('Choose a picture, video, or audio file to upload.');
      return;
    }
    setUploading(true);
    setError('');
    setFeedback('');
    try {
      await onUpload(file, {
        kind,
        title: title.trim() || file.name,
        description: description.trim(),
        tags: tags.trim(),
      });
      setFile(null);
      setTitle('');
      setDescription('');
      setTags('');
      if (fileInputRef.current) fileInputRef.current.value = '';
      setFeedback('Uploaded to the local caregiver gallery. The assistant will check here before searching online.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Upload failed.');
    } finally {
      setUploading(false);
    }
  }

  async function handleDelete(item: GalleryItem) {
    setBusyId(item.id);
    setError('');
    setFeedback('');
    try {
      await onDelete(item.id);
      setFeedback(`Removed "${item.title}" from the gallery.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not delete item.');
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="space-y-10">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Caregiver Gallery</h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-600">
          Upload family photos, saved videos, or favorite songs once so the assistant plays them straight from local storage without needing to search the web.
        </p>
      </div>

      {previewMode && (
        <div className="rounded-md border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-900">
          Preview mode uses temporary in-browser media URLs. Connect the local Python bridge to persist uploads to disk under <code>data/gallery/</code>.
        </div>
      )}

      {feedback && (
        <div role="status" className="rounded-md border border-teal-200 bg-teal-50 px-4 py-2.5 text-sm text-teal-900">
          {feedback}
        </div>
      )}

      {error && (
        <div role="alert" className="rounded-md border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-900">
          {error}
        </div>
      )}

      {/* Upload form */}
      <form
        onSubmit={(e) => void handleSubmit(e)}
        className="space-y-4 rounded-lg border border-slate-200 bg-white p-6"
      >
        <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
          <Upload className="h-4 w-4 text-teal-700" aria-hidden="true" />
          Upload media
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-12">
          <div className="sm:col-span-5">
            <label className="block text-xs font-medium text-slate-600">
              File (photo, MP4/WebM video, or MP3/WAV/M4A song)
            </label>
            <input
              ref={fileInputRef}
              type="file"
              accept="image/*,video/*,audio/*"
              onChange={handleFileChange}
              className="mt-1.5 block w-full text-sm text-slate-600 file:mr-3 file:rounded-md file:border-0 file:bg-teal-50 file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-teal-800 hover:file:bg-teal-100"
            />
          </div>

          <div className="sm:col-span-2">
            <label className="block text-xs font-medium text-slate-600">Type</label>
            <select
              value={kind}
              onChange={(e) => setKind(e.target.value as 'image' | 'video' | 'music')}
              className="mt-1.5 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-teal-600 focus:outline-none focus:ring-1 focus:ring-teal-600"
            >
              <option value="image">Picture</option>
              <option value="video">Video</option>
              <option value="music">Music</option>
            </select>
          </div>

          <div className="sm:col-span-5">
            <label className="block text-xs font-medium text-slate-600">Title</label>
            <input
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="e.g. Grandkids at the beach, Chopin Nocturne"
              className="mt-1.5 w-full rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-teal-600 focus:outline-none focus:ring-1 focus:ring-teal-600"
            />
          </div>

          <div className="sm:col-span-6">
            <label className="block text-xs font-medium text-slate-600">Description (helps the assistant match requests)</label>
            <input
              type="text"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="e.g. Summer picnic in Portland with Maya and Leo"
              className="mt-1.5 w-full rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-teal-600 focus:outline-none focus:ring-1 focus:ring-teal-600"
            />
          </div>

          <div className="sm:col-span-4">
            <label className="block text-xs font-medium text-slate-600">Tags (optional)</label>
            <input
              type="text"
              value={tags}
              onChange={(e) => setTags(e.target.value)}
              placeholder="family, beach, classical, relaxing"
              className="mt-1.5 w-full rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-teal-600 focus:outline-none focus:ring-1 focus:ring-teal-600"
            />
          </div>

          <div className="flex items-end sm:col-span-2">
            <button
              type="submit"
              disabled={uploading || !file}
              className="w-full rounded-md bg-teal-700 px-4 py-2 text-xs font-medium text-white transition-colors hover:bg-teal-800 disabled:opacity-50"
            >
              {uploading ? 'Uploading…' : 'Upload'}
            </button>
          </div>
        </div>
      </form>

      {/* Filter bar */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="inline-flex flex-wrap items-center gap-1 rounded-lg bg-slate-100 p-1">
          {FILTER_TABS.map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setFilter(tab.id)}
              className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                filter === tab.id
                  ? 'bg-white text-slate-900 shadow-sm'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
        <div className="font-mono text-xs text-slate-500 tabular-nums">
          {visible.length} item{visible.length === 1 ? '' : 's'}
        </div>
      </div>

      {/* Gallery grid */}
      {visible.length === 0 ? (
        <div className="rounded-lg border border-slate-200 bg-white px-6 py-12 text-center text-sm text-slate-500">
          No uploaded media in this view yet. Add photos, videos, or music above so the assistant can share them instantly.
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {visible.map((item) => {
            const Icon = item.kind === 'video' ? Film : item.kind === 'music' ? Music : ImageIcon;
            return (
              <div
                key={item.id}
                className="flex flex-col overflow-hidden rounded-lg border border-slate-200 bg-white"
              >
                <div className="flex aspect-video items-center justify-center bg-slate-100">
                  {item.kind === 'image' ? (
                    <img
                      src={item.media_url}
                      alt={item.title}
                      className="h-full w-full object-cover"
                    />
                  ) : item.kind === 'video' ? (
                    <video
                      src={item.media_url}
                      controls
                      preload="metadata"
                      className="h-full w-full bg-slate-950"
                    />
                  ) : (
                    <div className="flex w-full flex-col items-center gap-3 px-4">
                      <Music className="h-8 w-8 text-teal-700" aria-hidden="true" />
                      <audio src={item.media_url} controls preload="metadata" className="w-full" />
                    </div>
                  )}
                </div>

                <div className="flex flex-1 flex-col gap-2 p-4">
                  <div className="flex items-center justify-between gap-2 text-xs text-slate-500">
                    <span className="inline-flex items-center gap-1 capitalize">
                      <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                      {item.kind}
                    </span>
                    <span className="font-mono tabular-nums">{formatBytes(item.size_bytes)}</span>
                  </div>

                  <div className="text-sm font-semibold text-slate-900">{item.title}</div>
                  {item.description && (
                    <p className="text-xs leading-relaxed text-slate-600">{item.description}</p>
                  )}
                  {item.tags && (
                    <p className="text-[11px] text-slate-400">Tags: {item.tags}</p>
                  )}
                  <div className="mt-auto flex items-center justify-between gap-2 border-t border-slate-100 pt-3">
                    <button
                      type="button"
                      onClick={() => onShowOnTablet(item)}
                      className="inline-flex items-center gap-1.5 rounded-md bg-teal-700 px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-teal-800 whitespace-nowrap shrink-0"
                    >
                      <Tv className="h-3.5 w-3.5" aria-hidden="true" />
                      Show on Tablet
                    </button>
                    <button
                      type="button"
                      disabled={busyId === item.id}
                      onClick={() => void handleDelete(item)}
                      className="inline-flex items-center gap-1 rounded-md px-2.5 py-1.5 text-xs font-medium text-rose-700 transition-colors hover:bg-rose-50 disabled:opacity-50 whitespace-nowrap shrink-0"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      Delete
                    </button>
                  </div>
                  <div className="text-[11px] text-slate-400">{formatDateTime(item.created_at)}</div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
