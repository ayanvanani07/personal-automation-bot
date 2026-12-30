import { useEffect, useMemo, useRef, useState } from 'react';

import { SearchIcon } from '@/components/UI/Icons';
import { NAVIGATION_ITEMS, type ActiveRouteId } from '@/constants/app';
import { useDialogA11y } from '@/hooks/useDialogA11y';
import { apiClient } from '@/services/api/api-client';

import './CommandPalette.css';

interface CommandEntry {
  id: string;
  kind: string;
  title: string;
  subtitle: string;
  route: ActiveRouteId;
  shortcut?: string;
}

interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  onNavigate: (route: ActiveRouteId) => void;
}

export function CommandPalette({ open, onClose, onNavigate }: CommandPaletteProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const panelRef = useRef<HTMLDivElement | null>(null);
  useDialogA11y(open, panelRef, onClose);
  const [query, setQuery] = useState('');
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [remoteEntries, setRemoteEntries] = useState<CommandEntry[]>([]);
  const [isLoadingIndex, setIsLoadingIndex] = useState(false);

  const staticCommands: CommandEntry[] = useMemo(
    () =>
      NAVIGATION_ITEMS.filter((item) => item.active).map((item) => ({
        id: `nav:${item.id}`,
        kind: 'Navigation',
        title: `Open ${item.label}`,
        subtitle: `Navigate to ${item.section} workspace`,
        route: item.id,
        shortcut: item.shortcut,
      })),
    [],
  );

  useEffect(() => {
    if (!open) {
      return;
    }
    setQuery('');
    setSelectedIndex(0);
    window.setTimeout(() => inputRef.current?.focus(), 0);
    setIsLoadingIndex(true);

    void Promise.allSettled([
      apiClient.listConversations(15, 0),
      apiClient.listTools(100, 0),
      apiClient.listSchedules({ limit: 20, offset: 0 }),
      apiClient.listMemories({ limit: 20, offset: 0 }),
      apiClient.getWorkflowIntelligenceOverview(),
      apiClient.listExecutions({ limit: 15, offset: 0 }),
      apiClient.listIntegrations(),
    ]).then(([convRes, toolRes, schedRes, memRes, wiRes, execRes, intRes]) => {
      const next: CommandEntry[] = [];

      if (convRes.status === 'fulfilled') {
        for (const conv of convRes.value.items) {
          next.push({
            id: `conv:${conv.id}`,
            kind: 'Conversation',
            title: conv.title,
            subtitle: `Updated ${new Date(conv.updated_at).toLocaleString()}`,
            route: 'assistant',
          });
        }
      }
      if (toolRes.status === 'fulfilled') {
        for (const tool of toolRes.value.items) {
          next.push({
            id: `tool:${tool.name}`,
            kind: 'Tool',
            title: tool.name,
            subtitle: `${tool.category} · ${tool.default_risk.toUpperCase()} · ${tool.description ?? ''}`,
            route: 'tools',
          });
        }
      }
      if (schedRes.status === 'fulfilled') {
        for (const sched of schedRes.value.items) {
          next.push({
            id: `sched:${sched.id}`,
            kind: 'Schedule',
            title: sched.name,
            subtitle: `${sched.trigger_type} · ${sched.status} · ${sched.timezone}`,
            route: 'scheduler',
          });
        }
      }
      if (memRes.status === 'fulfilled') {
        for (const mem of memRes.value.items) {
          next.push({
            id: `mem:${mem.id}`,
            kind: 'Memory',
            title: mem.title,
            subtitle: `${mem.category} · ${mem.content.slice(0, 80)}`,
            route: 'memory',
          });
        }
      }
      if (wiRes.status === 'fulfilled') {
        for (const wf of wiRes.value.workflows) {
          next.push({
            id: `wf:${wf.id}`,
            kind: 'Workflow',
            title: wf.name,
            subtitle: `${wf.enabled ? 'Enabled' : 'Paused'} · ${(wf.definition.tools ?? []).join(', ')}`,
            route: 'workflow-intelligence',
          });
        }
      }
      if (execRes.status === 'fulfilled') {
        for (const ex of execRes.value.items) {
          next.push({
            id: `exec:${ex.id}`,
            kind: 'Execution',
            title: `Run ${ex.id.slice(0, 8)} (${ex.status})`,
            subtitle: `${ex.completed_steps}/${ex.total_steps} steps · ${new Date(ex.created_at).toLocaleString()}`,
            route: 'history',
          });
        }
      }
      if (intRes.status === 'fulfilled') {
        for (const prov of intRes.value.providers) {
          next.push({
            id: `int:${prov.provider}`,
            kind: 'Integration',
            title: prov.display_name,
            subtitle: `${prov.connected_count} connected account(s)`,
            route: 'integrations',
          });
        }
      }

      setRemoteEntries(next);
      setIsLoadingIndex(false);
    });
  }, [open]);

  const filtered = useMemo(() => {
    const combined = [...staticCommands, ...remoteEntries];
    const q = query.trim().toLowerCase();
    if (!q) {
      return combined.slice(0, 24);
    }
    return combined
      .filter(
        (entry) =>
          entry.title.toLowerCase().includes(q) ||
          entry.subtitle.toLowerCase().includes(q) ||
          entry.kind.toLowerCase().includes(q),
      )
      .slice(0, 30);
  }, [query, staticCommands, remoteEntries]);

  useEffect(() => {
    setSelectedIndex(0);
  }, [filtered.length]);

  if (!open) {
    return null;
  }

  const executeSelection = (entry: CommandEntry | undefined) => {
    if (!entry) {
      return;
    }
    onNavigate(entry.route);
    onClose();
  };

  return (
    <div className="cmd-palette__backdrop motion-backdrop" role="presentation" onClick={onClose}>
      <div
        ref={panelRef}
        tabIndex={-1}
        className="cmd-palette__panel motion-dialog"
        role="dialog"
        aria-modal="true"
        aria-label="Global Search and Command Palette"
        onClick={(e) => e.stopPropagation()}
        onKeyDown={(e) => {
          if (e.key === 'Escape') {
            onClose();
          } else if (e.key === 'ArrowDown') {
            e.preventDefault();
            setSelectedIndex((prev) => Math.min(filtered.length - 1, prev + 1));
          } else if (e.key === 'ArrowUp') {
            e.preventDefault();
            setSelectedIndex((prev) => Math.max(0, prev - 1));
          } else if (e.key === 'Enter') {
            e.preventDefault();
            executeSelection(filtered[selectedIndex]);
          }
        }}
      >
        <div className="cmd-palette__search-bar">
          <SearchIcon className="cmd-palette__search-icon" />
          <input
            ref={inputRef}
            type="text"
            className="cmd-palette__input"
            aria-label="Search workspaces, tools, memories, workflows, schedules, or executions"
            placeholder="Type a workspace, tool, memory, workflow, schedule, or integration..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <button type="button" className="ui-btn" onClick={onClose}>
            Esc
          </button>
        </div>

        <div className="cmd-palette__results" role="listbox" aria-label="Search results">
          {filtered.length === 0 ? (
            <p className="ui-empty__message cmd-palette__empty">
              No matching commands or records found.
            </p>
          ) : (
            filtered.map((entry, idx) => (
              <button
                key={entry.id}
                type="button"
                role="option"
                aria-selected={idx === selectedIndex}
                className={`cmd-palette__item ${
                  idx === selectedIndex ? 'cmd-palette__item--selected' : ''
                }`}
                onClick={() => executeSelection(entry)}
              >
                <div className="cmd-palette__item-main">
                  <span className="cmd-palette__item-title">{entry.title}</span>
                  <span className="cmd-palette__item-sub">{entry.subtitle}</span>
                </div>
                <span className="cmd-palette__kind">
                  {entry.shortcut ? `${entry.kind} · ${entry.shortcut}` : entry.kind}
                </span>
              </button>
            ))
          )}
        </div>

        <div className="cmd-palette__footer mono">
          <span>{isLoadingIndex ? 'Indexing live workspace records...' : `${filtered.length} result(s)`}</span>
          <span>↑↓ Navigate · Enter Open · Esc Close</span>
        </div>
      </div>
    </div>
  );
}
