import { useRef, useState } from "react";
import { createFromFile, createFromUrl, Options } from "./api";
import HandsChips from "./HandsChips";
import { fmtSize } from "./notes";
import SettingsPanel from "./SettingsPanel";

interface Props {
  options: Options;
  onOptions: (o: Options) => void;
  onStarted: (id: string) => void;
}

const VIDEO = /\.(mp4|mkv|webm|avi|mov|m4v|mpg|mpeg|flv|wmv)$/i;

export default function StartForm({ options, onOptions, onStarted }: Props) {
  const [url, setUrl] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);

  const pick = (f: File | undefined | null) => {
    if (!f) return;
    if (!f.type.startsWith("video/") && !VIDEO.test(f.name)) {
      setError("Not a video file. Use .mp4, .mkv, .mov or .webm.");
      return;
    }
    setError(null);
    setFile(f);
    setUrl("");
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const job = file ? await createFromFile(file) : await createFromUrl(url.trim());
      onStarted(job.id);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  };

  return (
    <form className="card" onSubmit={submit}>
      <div
        className={"drop" + (over ? " over" : "") + (file ? " has" : "")}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); pick(e.dataTransfer.files[0]); }}
        onClick={() => input.current?.click()}
        role="button" tabIndex={0}
        onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), input.current?.click())}
      >
        <input ref={input} type="file" accept="video/*,.mkv,.webm" hidden onChange={(e) => pick(e.target.files?.[0])} />
        {file ? (
          <>
            <strong>{file.name}</strong>
            <span className="muted">{fmtSize(file.size)} · <button type="button" className="link" onClick={(e) => { e.stopPropagation(); setFile(null); }}>remove</button></span>
          </>
        ) : (
          <strong>Drop a video here, or click to choose one</strong>
        )}
      </div>

      <div className="or"><span>or</span></div>
      <label>
        YouTube link
        <input type="url" placeholder="https://youtu.be/…" value={url} disabled={!!file} onChange={(e) => setUrl(e.target.value)} />
      </label>

      <fieldset>
        <legend>Hands</legend>
        <HandsChips value={options} onChange={onOptions} />
      </fieldset>

      <details>
        <summary>More options</summary>
        <SettingsPanel value={options} onChange={onOptions} />
      </details>

      {error && <p className="notice err" role="alert">{error}</p>}
      <button className="primary big" disabled={busy || (!file && !url.trim())}>
        {busy ? (file ? "Opening…" : "Starting…") : "Continue"}
      </button>
    </form>
  );
}
