import { useCallback, useEffect, useState } from "react";
import { deleteProject, getProjects, Project, ProjectList } from "./api";
import { fmtAgo, fmtSize, fmtTime } from "./notes";

const FEW = 5;

const count = (n: number, one: string, many: string) => `${n.toLocaleString()} ${n === 1 ? one : many}`;

/** The songs converted before, on the start page. Shows nothing until there is one. */
export default function Projects({ onOpen }: { onOpen: (id: string) => void }) {
  const [list, setList] = useState<ProjectList | null>(null);
  const [all, setAll] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    getProjects().then(setList).catch((e) => setError(e.message));
  }, []);
  useEffect(load, [load]);

  const remove = async (p: Project) => {
    const fixes = p.edits ? ` and your ${count(p.edits, "fix", "fixes")}` : "";
    if (!window.confirm(`Delete “${p.title}”${fixes}? MIDI files you downloaded are not touched.`)) return;
    setError(null);
    try {
      await deleteProject(p.id);
    } catch (e) {
      setError((e as Error).message);
    }
    load();
  };

  if (error && !list) return <p className="notice err" role="alert">{error}</p>;
  if (!list?.projects.length) return null;
  const shown = all ? list.projects : list.projects.slice(0, FEW);
  return (
    <section className="card projects" aria-label="Your songs">
      <div className="row between">
        <h2>Your songs</h2>
        <span className="muted small" title={list.folder}>{fmtSize(list.size)} on this computer</span>
      </div>
      {error && <p className="notice err" role="alert">{error}</p>}
      <ul>
        {shown.map((p) => (
          <li key={p.id}>
            <button type="button" className="open" onClick={() => onOpen(p.id)}>
              <strong>{p.title || "Untitled"}</strong>
              <span className="muted small">
                {[count(p.notes, "note", "notes"), fmtTime(p.seconds), p.edits ? count(p.edits, "fix", "fixes") : "", fmtAgo(p.changed), fmtSize(p.size)]
                  .filter(Boolean).join(" · ")}
                {!p.has_video && " · video missing"}
              </span>
            </button>
            <button type="button" className="link" onClick={() => remove(p)} aria-label={`Delete ${p.title}`}>Delete</button>
          </li>
        ))}
      </ul>
      {list.projects.length > FEW && (
        <button type="button" className="link" onClick={() => setAll(!all)}>
          {all ? "Show fewer" : `Show all ${list.projects.length}`}
        </button>
      )}
    </section>
  );
}
