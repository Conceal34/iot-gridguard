import { useEffect, useState } from "react";
import { Settings, X } from "lucide-react";
import { getApiBaseUrl, getStoredApiKey, setApiConfig } from "../api/client";

interface ServerSettingsModalProps {
  open: boolean;
  onClose: () => void;
  onSaved: () => void;
}

export function ServerSettingsModal({ open, onClose, onSaved }: ServerSettingsModalProps) {
  const [baseUrl, setBaseUrl] = useState(getApiBaseUrl());
  const [apiKey, setApiKey] = useState(getStoredApiKey());

  useEffect(() => {
    if (open) {
      setBaseUrl(getApiBaseUrl());
      setApiKey(getStoredApiKey());
    }
  }, [open]);

  if (!open) return null;

  const handleSave = (e: React.FormEvent) => {
    e.preventDefault();
    setApiConfig(baseUrl, apiKey);
    onSaved();
    onClose();
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
      <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-5 shadow-xl dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 font-semibold">
            <Settings className="h-4 w-4 text-sky-500" />
            Backend Connection Settings
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        <form onSubmit={handleSave} className="mt-4 space-y-3">
          <div>
            <label className="block text-xs font-medium text-slate-500 dark:text-slate-400">
              API Base URL (e.g. https://your-domain/api/v1 or http://192.168.1.10:8000/api/v1)
            </label>
            <input
              type="text"
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder="/api/v1"
              className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 font-mono text-xs dark:border-slate-700 dark:bg-slate-800"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-500 dark:text-slate-400">
              Optional X-API-Key (needed only for label confirmation / ML probe)
            </label>
            <input
              type="password"
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              placeholder="Leave empty if not configured"
              className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 font-mono text-xs dark:border-slate-700 dark:bg-slate-800"
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs dark:border-slate-700"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-500"
            >
              Save &amp; Reconnect
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
