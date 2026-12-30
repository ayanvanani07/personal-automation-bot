import { useCallback, useEffect, useState, type FormEvent } from 'react';

import { ConfirmDialog } from '@/components/ConfirmDialog/ConfirmDialog';
import { LoadingScreen } from '@/components/LoadingScreen/LoadingScreen';
import { useToast } from '@/hooks/useToast';
import { apiClient } from '@/services/api/api-client';
import { ApiError } from '@/services/api/api-errors';
import { websocketClient } from '@/services/websocket/websocket-client';
import type {
  MemoryCategoriesResponse,
  MemoryCategory,
  MemoryDetailItem,
  MemoryItem,
  MemorySettingsResponse,
  MemoryStatisticsResponse,
} from '@/types/api';

import './Memory.css';

type MemoryTabId = 'browse' | 'create' | 'settings' | 'system';

const PERSONAL_CATEGORIES: Array<{ label: string; value: MemoryCategory | '' }> = [
  { label: 'All Categories', value: '' },
  { label: 'User Preferences', value: 'user_preferences' },
  { label: 'Personal Context', value: 'personal_context' },
  { label: 'Project Memory', value: 'project_memory' },
  { label: 'Workflow Memory', value: 'workflow_memory' },
  { label: 'Temporary Context', value: 'temporary_context' },
];

export function Memory() {
  const { showToast } = useToast();
  const notify = useCallback(
    (title: string, variant: 'default' | 'critical' = 'default') => {
      showToast({ title, variant });
    },
    [showToast],
  );

  const [activeTab, setActiveTab] = useState<MemoryTabId>('browse');
  const [isLoading, setIsLoading] = useState(true);
  const [isBusy, setIsBusy] = useState(false);

  const [stats, setStats] = useState<MemoryStatisticsResponse | null>(null);
  const [categoriesInfo, setCategoriesInfo] = useState<MemoryCategoriesResponse | null>(null);
  const [settings, setSettings] = useState<MemorySettingsResponse | null>(null);
  const [memories, setMemories] = useState<MemoryItem[]>([]);
  const [selectedDetail, setSelectedDetail] = useState<MemoryDetailItem | null>(null);

  // Filters
  const [searchQuery, setSearchQuery] = useState('');
  const [categoryFilter, setCategoryFilter] = useState<MemoryCategory | ''>('');
  const [viewMode, setViewMode] = useState<'active' | 'pending' | 'archived'>('active');

  // Edit form synced with selectedDetail
  const [editTitle, setEditTitle] = useState('');
  const [editContent, setEditContent] = useState('');
  const [editCategory, setEditCategory] = useState<MemoryCategory>('user_preferences');
  const [editImportant, setEditImportant] = useState(false);
  const [editApproved, setEditApproved] = useState(true);

  // Create form
  const [newCategory, setNewCategory] = useState<MemoryCategory>('project_memory');
  const [newTitle, setNewTitle] = useState('');
  const [newContent, setNewContent] = useState('');
  const [newImportant, setNewImportant] = useState(false);
  const [newApproved, setNewApproved] = useState(true);
  const [newTtlSeconds, setNewTtlSeconds] = useState(3600);

  // Settings form
  const [cfgEnabled, setCfgEnabled] = useState(true);
  const [cfgAutoExtract, setCfgAutoExtract] = useState(true);
  const [cfgRequireApproval, setCfgRequireApproval] = useState(true);
  const [cfgTempTtl, setCfgTempTtl] = useState(86400);
  const [cfgRetentionDays, setCfgRetentionDays] = useState(90);

  // Destructive confirmation modals
  const [deleteTarget, setDeleteTarget] = useState<MemoryItem | null>(null);
  const [confirmClearTemp, setConfirmClearTemp] = useState(false);
  const [confirmClearAll, setConfirmClearAll] = useState(false);

  const selectDetailItem = useCallback(async (memoryId: string) => {
    try {
      const detail = await apiClient.getMemory(memoryId);
      setSelectedDetail(detail);
      setEditTitle(detail.title);
      setEditContent(detail.content);
      setEditCategory(detail.category);
      setEditImportant(detail.is_important);
      setEditApproved(detail.is_user_approved);
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Unable to load memory details.';
      notify(msg, 'critical');
    }
  }, [notify]);

  const loadWorkspace = useCallback(async () => {
    try {
      const archivedParam = viewMode === 'archived';
      const approvedParam = viewMode === 'pending' ? false : undefined;

      const [statsRes, catsRes, cfgRes, listRes] = await Promise.all([
        apiClient.getMemoryStatistics(),
        apiClient.getMemoryCategories(),
        apiClient.getMemorySettings(),
        apiClient.listMemories({
          category: categoryFilter || undefined,
          archived: archivedParam,
          approved: approvedParam,
          q: searchQuery.trim() || undefined,
          limit: 60,
          offset: 0,
        }),
      ]);

      setStats(statsRes);
      setCategoriesInfo(catsRes);
      setSettings(cfgRes);
      setCfgEnabled(cfgRes.enabled);
      setCfgAutoExtract(cfgRes.auto_extract_enabled);
      setCfgRequireApproval(cfgRes.require_approval_for_persistent);
      setCfgTempTtl(cfgRes.temporary_ttl_seconds);
      setCfgRetentionDays(cfgRes.retention_days);
      setMemories(listRes.items);

      if (selectedDetail && !listRes.items.some((m) => m.id === selectedDetail.id)) {
        setSelectedDetail(null);
      }
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to load memory workspace.';
      notify(msg, 'critical');
    } finally {
      setIsLoading(false);
    }
  }, [categoryFilter, searchQuery, viewMode, selectedDetail, notify]);

  useEffect(() => {
    void loadWorkspace();
  }, [loadWorkspace]);

  useEffect(() => {
    const unsubscribe = websocketClient.subscribe((event) => {
      if (event.event_type.startsWith('memory.')) {
        void loadWorkspace();
      }
    });
    return unsubscribe;
  }, [loadWorkspace]);

  const handleRankedSearch = async (event: FormEvent) => {
    event.preventDefault();
    if (!searchQuery.trim()) {
      await loadWorkspace();
      return;
    }
    setIsBusy(true);
    try {
      const res = await apiClient.searchMemories(
        searchQuery.trim(),
        categoryFilter || undefined,
        viewMode === 'pending',
      );
      setMemories(res.items.map((item) => item.memory));
      notify(`Matched ${res.total} ranked memory item(s).`);
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Memory search failed.';
      notify(msg, 'critical');
    } finally {
      setIsBusy(false);
    }
  };

  const handleCreateMemory = async (event: FormEvent) => {
    event.preventDefault();
    setIsBusy(true);
    try {
      const created = await apiClient.createMemory({
        category: newCategory,
        title: newTitle.trim(),
        content: newContent.trim(),
        is_important: newImportant,
        is_user_approved: newApproved,
        ttl_seconds: newCategory === 'temporary_context' ? Number(newTtlSeconds) : null,
      });
      notify(`Saved memory "${created.title}".`);
      setNewTitle('');
      setNewContent('');
      setNewImportant(false);
      setActiveTab('browse');
      await loadWorkspace();
      await selectDetailItem(created.id);
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to create memory.';
      notify(msg, 'critical');
    } finally {
      setIsBusy(false);
    }
  };

  const handleSaveEdit = async (event: FormEvent) => {
    event.preventDefault();
    if (!selectedDetail) {
      return;
    }
    setIsBusy(true);
    try {
      await apiClient.updateMemory(selectedDetail.id, {
        title: editTitle.trim(),
        content: editContent.trim(),
        category: editCategory,
        is_important: editImportant,
        is_user_approved: editApproved,
      });
      notify(`Updated "${editTitle.trim()}".`);
      await loadWorkspace();
      await selectDetailItem(selectedDetail.id);
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to update memory.';
      notify(msg, 'critical');
    } finally {
      setIsBusy(false);
    }
  };

  const handleArchiveToggle = async () => {
    if (!selectedDetail) {
      return;
    }
    setIsBusy(true);
    try {
      if (selectedDetail.is_archived) {
        await apiClient.restoreMemory(selectedDetail.id);
        notify('Restored memory to active retrieval.');
      } else {
        await apiClient.archiveMemory(selectedDetail.id);
        notify('Archived memory out of active retrieval.');
      }
      setSelectedDetail(null);
      await loadWorkspace();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Archive operation failed.';
      notify(msg, 'critical');
    } finally {
      setIsBusy(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) {
      return;
    }
    setIsBusy(true);
    try {
      await apiClient.deleteMemory(deleteTarget.id);
      notify(`Deleted memory "${deleteTarget.title}".`);
      setDeleteTarget(null);
      setSelectedDetail(null);
      await loadWorkspace();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to delete memory.';
      notify(msg, 'critical');
    } finally {
      setIsBusy(false);
    }
  };

  const handleSaveSettings = async (event: FormEvent) => {
    event.preventDefault();
    setIsBusy(true);
    try {
      await apiClient.updateMemorySettings({
        enabled: cfgEnabled,
        auto_extract_enabled: cfgAutoExtract,
        require_approval_for_persistent: cfgRequireApproval,
        temporary_ttl_seconds: Number(cfgTempTtl),
        retention_days: Number(cfgRetentionDays),
      });
      notify('Updated memory preferences and retention controls.');
      await loadWorkspace();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to update memory settings.';
      notify(msg, 'critical');
    } finally {
      setIsBusy(false);
    }
  };

  const handleConfirmClearTemporary = async () => {
    setIsBusy(true);
    try {
      const res = await apiClient.clearTemporaryMemories();
      notify(`Cleared ${res.deleted_count} temporary memory item(s).`);
      setConfirmClearTemp(false);
      setSelectedDetail(null);
      await loadWorkspace();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to clear temporary memory.';
      notify(msg, 'critical');
    } finally {
      setIsBusy(false);
    }
  };

  const handleConfirmClearAll = async () => {
    setIsBusy(true);
    try {
      const res = await apiClient.clearAllMemories('CLEAR ALL MEMORIES');
      notify(`Erased ${res.deleted_count} stored memory item(s).`);
      setConfirmClearAll(false);
      setSelectedDetail(null);
      await loadWorkspace();
    } catch (error) {
      const msg = error instanceof ApiError ? error.message : 'Failed to clear memories.';
      notify(msg, 'critical');
    } finally {
      setIsBusy(false);
    }
  };

  if (isLoading) {
    return <LoadingScreen message="Loading Memory System & settings..." />;
  }

  return (
    <div className="memory-page">
      <section className="memory-page__kpis" aria-label="Memory overview">
        <div className="memory-page__kpi-card">
          <span className="memory-page__kpi-label">Total Memories</span>
          <span className="memory-page__kpi-value">{stats?.total_memories ?? 0}</span>
        </div>
        <div className="memory-page__kpi-card">
          <span className="memory-page__kpi-label">User Preferences</span>
          <span className="memory-page__kpi-value">{stats?.user_preferences_count ?? 0}</span>
        </div>
        <div className="memory-page__kpi-card">
          <span className="memory-page__kpi-label">Project Memories</span>
          <span className="memory-page__kpi-value">{stats?.project_memories_count ?? 0}</span>
        </div>
        <div className="memory-page__kpi-card">
          <span className="memory-page__kpi-label">Workflow Memories</span>
          <span className="memory-page__kpi-value">{stats?.workflow_memories_count ?? 0}</span>
        </div>
        <div className="memory-page__kpi-card">
          <span className="memory-page__kpi-label">Temporary Context</span>
          <span className="memory-page__kpi-value">{stats?.temporary_memories ?? 0}</span>
        </div>
        <div className="memory-page__kpi-card">
          <span className="memory-page__kpi-label">Pending Approval</span>
          <span className="memory-page__kpi-value">{stats?.pending_approval_memories ?? 0}</span>
        </div>
      </section>

      <div className="memory-page__toolbar">
        <div className="memory-page__tabs" role="tablist">
          <button
            type="button"
            className={`memory-page__tab ${activeTab === 'browse' ? 'memory-page__tab--active' : ''}`}
            onClick={() => setActiveTab('browse')}
          >
            Browse &amp; Search
          </button>
          <button
            type="button"
            className={`memory-page__tab ${activeTab === 'create' ? 'memory-page__tab--active' : ''}`}
            onClick={() => setActiveTab('create')}
          >
            Add Memory
          </button>
          <button
            type="button"
            className={`memory-page__tab ${activeTab === 'settings' ? 'memory-page__tab--active' : ''}`}
            onClick={() => setActiveTab('settings')}
          >
            Preferences &amp; Retention
          </button>
          <button
            type="button"
            className={`memory-page__tab ${activeTab === 'system' ? 'memory-page__tab--active' : ''}`}
            onClick={() => setActiveTab('system')}
          >
            System Knowledge
          </button>
        </div>

        <div className="memory-page__actions">
          <span className="memory-page__badge">
            {settings?.enabled ? 'Memory Active' : 'Memory Disabled'}
          </span>
          <button
            type="button"
            className="memory-page__btn"
            disabled={isBusy}
            onClick={() => void loadWorkspace()}
          >
            Refresh
          </button>
        </div>
      </div>

      {activeTab === 'browse' && (
        <div className="memory-page__split">
          <section className="memory-page__panel" aria-label="Stored memories list">
            <div className="memory-page__panel-header">
              <div>
                <h2>Stored Memories</h2>
                <p className="memory-page__hint">
                  Only user-approved, non-expired memories inform AI context. Passwords and tokens are
                  strictly blocked.
                </p>
              </div>
              <div className="memory-page__actions">
                <button
                  type="button"
                  className={`memory-page__btn ${viewMode === 'active' ? 'memory-page__btn--primary' : ''}`}
                  onClick={() => setViewMode('active')}
                >
                  Active
                </button>
                <button
                  type="button"
                  className={`memory-page__btn ${viewMode === 'pending' ? 'memory-page__btn--primary' : ''}`}
                  onClick={() => setViewMode('pending')}
                >
                  Pending ({stats?.pending_approval_memories ?? 0})
                </button>
                <button
                  type="button"
                  className={`memory-page__btn ${viewMode === 'archived' ? 'memory-page__btn--primary' : ''}`}
                  onClick={() => setViewMode('archived')}
                >
                  Archived
                </button>
              </div>
            </div>

            <form className="memory-page__search-row" onSubmit={(e) => void handleRankedSearch(e)}>
              <input
                type="text"
                className="memory-page__input"
                placeholder="Search memories by keyword, project, tool..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
              />
              <select
                className="memory-page__select"
                value={categoryFilter}
                onChange={(e) => setCategoryFilter(e.target.value as MemoryCategory | '')}
              >
                {PERSONAL_CATEGORIES.map((opt) => (
                  <option key={opt.label} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
              <button type="submit" className="memory-page__btn memory-page__btn--primary" disabled={isBusy}>
                Search
              </button>
            </form>

            {memories.length === 0 ? (
              <div className="memory-page__empty">No memories match the selected filter.</div>
            ) : (
              <div className="memory-page__list">
                {memories.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className={`memory-page__item ${
                      selectedDetail?.id === item.id ? 'memory-page__item--selected' : ''
                    }`}
                    onClick={() => void selectDetailItem(item.id)}
                  >
                    <div className="memory-page__item-top">
                      <span className="memory-page__item-title">{item.title}</span>
                      <div className="memory-page__badges">
                        <span className="memory-page__badge">{item.category}</span>
                        {item.is_important && (
                          <span className="memory-page__badge memory-page__badge--accent">
                            IMPORTANT
                          </span>
                        )}
                        {!item.is_user_approved && (
                          <span className="memory-page__badge memory-page__badge--danger">
                            UNAPPROVED
                          </span>
                        )}
                      </div>
                    </div>
                    <p className="memory-page__item-preview">{item.content}</p>
                  </button>
                ))}
              </div>
            )}
          </section>

          <section className="memory-page__panel" aria-label="Memory details">
            {!selectedDetail ? (
              <div className="memory-page__empty">
                Select a memory on the left to inspect source metadata, timestamps, importance, or
                edit/delete it.
              </div>
            ) : (
              <>
                <div className="memory-page__panel-header">
                  <div>
                    <h3>{selectedDetail.title}</h3>
                    <p className="memory-page__hint mono">
                      Source: {selectedDetail.source_type}
                      {selectedDetail.source_reference ? ` (${selectedDetail.source_reference})` : ''}
                    </p>
                  </div>
                  <div className="memory-page__badges">
                    <span className="memory-page__badge">
                      Importance {Math.round(selectedDetail.importance_score * 100)}%
                    </span>
                    <span className="memory-page__badge">
                      Confidence {Math.round(selectedDetail.confidence_score * 100)}%
                    </span>
                  </div>
                </div>

                <div className="memory-page__meta-grid mono">
                  <span>Created: {new Date(selectedDetail.created_at).toLocaleString()}</span>
                  <span>Updated: {new Date(selectedDetail.updated_at).toLocaleString()}</span>
                  <span>
                    Expires:{' '}
                    {selectedDetail.expires_at
                      ? new Date(selectedDetail.expires_at).toLocaleString()
                      : 'Persistent'}
                  </span>
                  <span>
                    Last Accessed:{' '}
                    {selectedDetail.last_accessed_at
                      ? new Date(selectedDetail.last_accessed_at).toLocaleString()
                      : 'Never'}
                  </span>
                </div>

                <form className="memory-page__form" onSubmit={(e) => void handleSaveEdit(e)}>
                  <div className="memory-page__field">
                    <label htmlFor="edit-mem-title">Title</label>
                    <input
                      id="edit-mem-title"
                      required
                      className="memory-page__input"
                      value={editTitle}
                      onChange={(e) => setEditTitle(e.target.value)}
                    />
                  </div>
                  <div className="memory-page__field">
                    <label htmlFor="edit-mem-cat">Category</label>
                    <select
                      id="edit-mem-cat"
                      className="memory-page__select"
                      value={editCategory}
                      onChange={(e) => setEditCategory(e.target.value as MemoryCategory)}
                    >
                      {PERSONAL_CATEGORIES.filter((c) => c.value !== '').map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="memory-page__field">
                    <label htmlFor="edit-mem-content">Content</label>
                    <textarea
                      id="edit-mem-content"
                      required
                      className="memory-page__textarea"
                      value={editContent}
                      onChange={(e) => setEditContent(e.target.value)}
                    />
                  </div>

                  <div className="memory-page__actions">
                    <label className="memory-page__checkbox-row">
                      <input
                        type="checkbox"
                        checked={editImportant}
                        onChange={(e) => setEditImportant(e.target.checked)}
                      />
                      Mark Important
                    </label>
                    <label className="memory-page__checkbox-row">
                      <input
                        type="checkbox"
                        checked={editApproved}
                        onChange={(e) => setEditApproved(e.target.checked)}
                      />
                      User Approved for AI Context
                    </label>
                  </div>

                  <div className="memory-page__actions">
                    <button
                      type="submit"
                      className="memory-page__btn memory-page__btn--primary"
                      disabled={isBusy}
                    >
                      Save Changes
                    </button>
                    <button
                      type="button"
                      className="memory-page__btn"
                      disabled={isBusy}
                      onClick={() => void handleArchiveToggle()}
                    >
                      {selectedDetail.is_archived ? 'Restore' : 'Archive'}
                    </button>
                    <button
                      type="button"
                      className="memory-page__btn memory-page__btn--danger"
                      disabled={isBusy}
                      onClick={() => setDeleteTarget(selectedDetail)}
                    >
                      Delete Permanently
                    </button>
                  </div>
                </form>

                {selectedDetail.recent_access_logs.length > 0 && (
                  <div>
                    <p className="memory-page__hint">Recent Access Audit</p>
                    <div className="memory-page__meta-grid mono">
                      {selectedDetail.recent_access_logs.slice(0, 6).map((log) => (
                        <span key={log.id}>
                          {log.access_type.toUpperCase()} ({log.access_source}) -{' '}
                          {new Date(log.accessed_at).toLocaleTimeString()}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
              </>
            )}
          </section>
        </div>
      )}

      {activeTab === 'create' && (
        <section className="memory-page__panel" aria-label="Create memory">
          <div className="memory-page__panel-header">
            <div>
              <h2>Store Explicit User Memory</h2>
              <p className="memory-page__hint">
                Stored memories are scanned against secret policies and checked for duplicates before
                entering active retrieval.
              </p>
            </div>
          </div>

          <form className="memory-page__form" onSubmit={(e) => void handleCreateMemory(e)}>
            <div className="memory-page__field-row">
              <div className="memory-page__field">
                <label htmlFor="new-mem-cat">Category</label>
                <select
                  id="new-mem-cat"
                  className="memory-page__select"
                  value={newCategory}
                  onChange={(e) => setNewCategory(e.target.value as MemoryCategory)}
                >
                  {PERSONAL_CATEGORIES.filter((c) => c.value !== '').map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="memory-page__field">
                <label htmlFor="new-mem-title">Title</label>
                <input
                  id="new-mem-title"
                  required
                  className="memory-page__input"
                  placeholder="e.g. Primary Backend Workspace"
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                />
              </div>
              {newCategory === 'temporary_context' && (
                <div className="memory-page__field">
                  <label htmlFor="new-mem-ttl">Expiration TTL (seconds)</label>
                  <input
                    id="new-mem-ttl"
                    type="number"
                    min={60}
                    max={31536000}
                    className="memory-page__input mono"
                    value={newTtlSeconds}
                    onChange={(e) => setNewTtlSeconds(Number(e.target.value) || 3600)}
                  />
                </div>
              )}
            </div>

            <div className="memory-page__field">
              <label htmlFor="new-mem-content">Memory Fact / Instruction Preference</label>
              <textarea
                id="new-mem-content"
                required
                className="memory-page__textarea"
                placeholder="e.g. Use D:\personal-automation-bot for Python + React workspace tasks."
                value={newContent}
                onChange={(e) => setNewContent(e.target.value)}
              />
            </div>

            <div className="memory-page__actions">
              <label className="memory-page__checkbox-row">
                <input
                  type="checkbox"
                  checked={newImportant}
                  onChange={(e) => setNewImportant(e.target.checked)}
                />
                Mark as Important
              </label>
              <label className="memory-page__checkbox-row">
                <input
                  type="checkbox"
                  checked={newApproved}
                  onChange={(e) => setNewApproved(e.target.checked)}
                />
                Approve Immediately for AI Orchestration Context
              </label>
            </div>

            <div className="memory-page__actions">
              <button
                type="submit"
                className="memory-page__btn memory-page__btn--primary"
                disabled={isBusy}
              >
                Save Memory
              </button>
            </div>
          </form>
        </section>
      )}

      {activeTab === 'settings' && (
        <section className="memory-page__panel" aria-label="Memory preferences and retention">
          <div className="memory-page__panel-header">
            <div>
              <h2>Memory Governance &amp; Retention Controls</h2>
              <p className="memory-page__hint">
                Backed cleanly by AppSetting configuration keys (`memory.*`).
              </p>
            </div>
          </div>

          <form className="memory-page__form" onSubmit={(e) => void handleSaveSettings(e)}>
            <label className="memory-page__checkbox-row">
              <input
                type="checkbox"
                checked={cfgEnabled}
                onChange={(e) => setCfgEnabled(e.target.checked)}
              />
              Enable Personal &amp; Project Memory Subsystem
            </label>
            <label className="memory-page__checkbox-row">
              <input
                type="checkbox"
                checked={cfgAutoExtract}
                onChange={(e) => setCfgAutoExtract(e.target.checked)}
              />
              Extract Candidate Memories Automatically After Completed Executions
            </label>
            <label className="memory-page__checkbox-row">
              <input
                type="checkbox"
                checked={cfgRequireApproval}
                onChange={(e) => setCfgRequireApproval(e.target.checked)}
              />
              Require Explicit User Approval Before Extracted Persistent Memories Enter AI Prompts
            </label>

            <div className="memory-page__field-row">
              <div className="memory-page__field">
                <label htmlFor="cfg-temp-ttl">Temporary Memory Default TTL (seconds)</label>
                <input
                  id="cfg-temp-ttl"
                  type="number"
                  min={60}
                  max={31536000}
                  className="memory-page__input mono"
                  value={cfgTempTtl}
                  onChange={(e) => setCfgTempTtl(Number(e.target.value) || 86400)}
                />
              </div>
              <div className="memory-page__field">
                <label htmlFor="cfg-retention">Unapproved Candidate Retention (days)</label>
                <input
                  id="cfg-retention"
                  type="number"
                  min={1}
                  max={3650}
                  className="memory-page__input mono"
                  value={cfgRetentionDays}
                  onChange={(e) => setCfgRetentionDays(Number(e.target.value) || 90)}
                />
              </div>
            </div>

            <div className="memory-page__actions">
              <button
                type="submit"
                className="memory-page__btn memory-page__btn--primary"
                disabled={isBusy}
              >
                Save Preferences
              </button>
            </div>
          </form>

          <div className="memory-page__danger-zone">
            <strong>Destructive Memory Controls</strong>
            <p className="memory-page__hint">
              Deleted memories are removed immediately from the SQLite index and cannot reappear in
              cached AI context.
            </p>
            <div className="memory-page__actions">
              <button
                type="button"
                className="memory-page__btn memory-page__btn--danger"
                disabled={isBusy}
                onClick={() => setConfirmClearTemp(true)}
              >
                Clear Temporary Memories
              </button>
              <button
                type="button"
                className="memory-page__btn memory-page__btn--danger"
                disabled={isBusy}
                onClick={() => setConfirmClearAll(true)}
              >
                Clear All Stored Memories
              </button>
            </div>
          </div>
        </section>
      )}

      {activeTab === 'system' && categoriesInfo && (
        <section className="memory-page__panel" aria-label="Separated system knowledge">
          <div className="memory-page__panel-header">
            <div>
              <h2>Separated System Knowledge</h2>
              <p className="memory-page__hint">
                Runtime tools, connected services, and reusable workflows stay strictly isolated from
                personal memory storage.
              </p>
            </div>
            <span className="memory-page__badge memory-page__badge--accent">
              ISOLATED READ-ONLY SNAPSHOT
            </span>
          </div>

          <div className="memory-page__meta-grid mono">
            <span>Registered Tools: {categoriesInfo.system_knowledge.total_registered_tools}</span>
            <span>Enabled Tools: {categoriesInfo.system_knowledge.enabled_tools}</span>
            <span>
              Enabled Reusable Workflows: {categoriesInfo.system_knowledge.enabled_workflows_count}
            </span>
            <span>
              Connected Services: {categoriesInfo.system_knowledge.connected_integrations.length}
            </span>
          </div>

          <div className="memory-page__list">
            {categoriesInfo.categories.map((cat) => (
              <div key={cat.category} className="memory-page__item">
                <div className="memory-page__item-top">
                  <span className="memory-page__item-title">{cat.label}</span>
                  <div className="memory-page__badges">
                    <span className="memory-page__badge">Active: {cat.active_count}</span>
                    <span className="memory-page__badge">
                      Pending: {cat.pending_approval_count}
                    </span>
                    <span className="memory-page__badge">Archived: {cat.archived_count}</span>
                  </div>
                </div>
                <p className="memory-page__item-preview">{cat.description}</p>
              </div>
            ))}
          </div>
        </section>
      )}

      <ConfirmDialog
        open={deleteTarget !== null}
        title="Delete Memory Permanently"
        description={
          deleteTarget
            ? `Permanently delete memory "${deleteTarget.title}"? It will be erased from SQLite and excluded from all future retrieval and AI context.`
            : ''
        }
        confirmLabel="Delete Memory"
        variant="danger"
        isSubmitting={isBusy}
        onConfirm={() => void handleConfirmDelete()}
        onCancel={() => setDeleteTarget(null)}
      />

      <ConfirmDialog
        open={confirmClearTemp}
        title="Clear Temporary Memories"
        description="Delete all temporary_context memories immediately? Persistent approved memories remain intact."
        confirmLabel="Clear Temporary"
        variant="danger"
        isSubmitting={isBusy}
        onConfirm={() => void handleConfirmClearTemporary()}
        onCancel={() => setConfirmClearTemp(false)}
      />

      <ConfirmDialog
        open={confirmClearAll}
        title="Erase All Memories"
        description="Permanently delete every user preference, project memory, workflow memory, temporary context, and access trace? This cannot be undone."
        confirmLabel="Erase All Memories"
        variant="danger"
        isSubmitting={isBusy}
        onConfirm={() => void handleConfirmClearAll()}
        onCancel={() => setConfirmClearAll(false)}
      />
    </div>
  );
}
