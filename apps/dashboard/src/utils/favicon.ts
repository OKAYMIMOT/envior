import type { Project } from "../api/client";

function buildProjectSvg(_slug: string, name: string): string {
  if (name) {
    const letter = name.trim().charAt(0).toUpperCase() || "E";
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">
      <rect width="32" height="32" rx="8" fill="#315c4b"/>
      <text x="16" y="22" text-anchor="middle" font-family="system-ui,-apple-system,sans-serif" font-weight="700" font-size="18" fill="#f7f5f0">${letter}</text>
    </svg>`;
  }
  // Default Envior emblem (Movingon / Harborlight sage green & warm cream)
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">
    <rect width="32" height="32" rx="8" fill="#315c4b"/>
    <path d="M10.5 9.5h11v3h-7.75v2.75h6.5V18h-6.5v2.75H21.5v3h-11v-14.25z" fill="#f7f5f0"/>
  </svg>`;
}

export function getProjectIconDataUrl(project: Project | null): string {
  const svg = project ? buildProjectSvg(project.slug, project.name) : buildProjectSvg("", "");
  return `data:image/svg+xml,${encodeURIComponent(svg)}`;
}

export function updateBrowserTabIdentity(project: Project | null, sectionLabel: string): void {
  document.title = project ? `${project.name} · ${sectionLabel} — Envior` : `${sectionLabel} — Envior`;
  let link = document.querySelector<HTMLLinkElement>("link[rel='icon']");
  if (!link) {
    link = document.createElement("link");
    link.rel = "icon";
    document.head.appendChild(link);
  }
  link.type = "image/svg+xml";
  link.href = getProjectIconDataUrl(project);
}
