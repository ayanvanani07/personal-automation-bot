import { useCallback, useEffect, useState } from 'react';

import { useToast } from '@/hooks/useToast';
import { apiClient } from '@/services/api/api-client';
import { ApiError } from '@/services/api/api-errors';
import { websocketClient } from '@/services/websocket/websocket-client';
import type { ApprovalItem, ApprovalStatus, ExecutionLogItem } from '@/types/api';

export function useApprovals(filterStatus?: ApprovalStatus) {
  const { showToast } = useToast();
  const [approvals, setApprovals] = useState<ApprovalItem[]>([]);
  const [pendingCount, setPendingCount] = useState<number>(0);
  const [logs, setLogs] = useState<ExecutionLogItem[]>([]);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [isMutating, setIsMutating] = useState<boolean>(false);

  const refresh = useCallback(async () => {
    try {
      const [listRes, pendingRes, logsRes] = await Promise.all([
        apiClient.listApprovals(filterStatus, 50, 0),
        apiClient.listApprovals('pending', 1, 0),
        apiClient.listLogs(15, 0),
      ]);
      setApprovals(listRes.items);
      setPendingCount(pendingRes.total);
      setLogs(logsRes.items);
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Failed to load approvals.';
      showToast({ title: 'Approvals Load Failed', message, variant: 'critical' });
    } finally {
      setIsLoading(false);
    }
  }, [filterStatus, showToast]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    return websocketClient.subscribe((event) => {
      if (
        event.event_type === 'approval.requested' ||
        event.event_type === 'approval.decided' ||
        event.event_type === 'tool.executed'
      ) {
        void refresh();
      }
    });
  }, [refresh]);

  const approve = useCallback(
    async (approvalId: string): Promise<boolean> => {
      setIsMutating(true);
      try {
        await apiClient.approveRequest(approvalId);
        showToast({
          title: 'Approval Granted',
          message: 'Operation approved and logged.',
          variant: 'default',
        });
        await refresh();
        return true;
      } catch (error) {
        const message = error instanceof ApiError ? error.message : 'Approval update failed.';
        showToast({ title: 'Approval Failed', message, variant: 'critical' });
        return false;
      } finally {
        setIsMutating(false);
      }
    },
    [refresh, showToast],
  );

  const reject = useCallback(
    async (approvalId: string, reason?: string): Promise<boolean> => {
      setIsMutating(true);
      try {
        await apiClient.rejectRequest(approvalId, reason);
        showToast({
          title: 'Approval Rejected',
          message: reason || 'Operation rejected.',
          variant: 'critical',
        });
        await refresh();
        return true;
      } catch (error) {
        const message = error instanceof ApiError ? error.message : 'Rejection failed.';
        showToast({ title: 'Rejection Failed', message, variant: 'critical' });
        return false;
      } finally {
        setIsMutating(false);
      }
    },
    [refresh, showToast],
  );

  return {
    approvals,
    pendingCount,
    logs,
    isLoading,
    isMutating,
    refresh,
    approve,
    reject,
  };
}
