import { useCallback, useEffect, useRef, useState } from 'react';
import { api, RoleContext } from '../api';
import {
  AuditEventItem,
  BacktestResponse,
  NetworkOverview,
  PolicyReplayResponse,
  Proposal,
} from '../types';

export type TabId = 'dashboard' | 'timeline' | 'review' | 'evaluation';

/** Manage core network data, lazy evaluation data, JWT demo login, and status banners. */
export function usePharmacyData(ctx: RoleContext, scenario: string, tab: TabId) {
  const [overview, setOverview] = useState<NetworkOverview | null>(null);
  const [alerts, setAlerts] = useState<Proposal[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const selectedIdRef = useRef<number | null>(null);
  selectedIdRef.current = selectedId;

  const [replay, setReplay] = useState<PolicyReplayResponse | null>(null);
  const [backtest, setBacktest] = useState<BacktestResponse | null>(null);
  const [audit, setAudit] = useState<AuditEventItem[]>([]);
  const [coreLoading, setCoreLoading] = useState<boolean>(true);
  const [evalLoading, setEvalLoading] = useState<boolean>(false);
  const [stressMult, setStressMult] = useState<number>(1.0);
  const [supplierDelay, setSupplierDelay] = useState<number>(0);

  const loadCore = useCallback(
    async (activeScenario = scenario) => {
      setCoreLoading(true);
      try {
        await api.ensureToken(ctx);
        const [ov, al] = await Promise.all([
          api.getOverview(ctx),
          api.getAlerts(ctx, activeScenario),
        ]);
        setOverview(ov);
        const alertList = al.alerts || [];
        setAlerts(alertList);
        if (alertList.length > 0 && !alertList.some((x) => x.id === selectedIdRef.current)) {
          const medX = alertList.find((x) => x.medicine_sku === 'MED-X');
          const first = medX || alertList[0];
          if (first) setSelectedId(first.id);
        }
      } finally {
        setCoreLoading(false);
      }
    },
    [ctx, scenario],
  );

  const loadEvaluation = useCallback(async () => {
    setEvalLoading(true);
    try {
      const [rp, bt, au] = await Promise.all([
        api.getPolicyReplay(ctx, stressMult, supplierDelay),
        api.getBacktest(ctx, 7),
        api.getAudit(ctx),
      ]);
      setReplay(rp);
      setBacktest(bt);
      setAudit(au.events || []);
    } finally {
      setEvalLoading(false);
    }
  }, [ctx, stressMult, supplierDelay]);

  useEffect(() => {
    void loadCore();
  }, [ctx.role, ctx.facility, scenario, loadCore]);

  useEffect(() => {
    if (tab === 'evaluation') {
      void loadEvaluation();
    }
  }, [tab, loadEvaluation]);

  return {
    overview,
    alerts,
    selectedId,
    setSelectedId,
    replay,
    backtest,
    audit,
    coreLoading,
    evalLoading,
    stressMult,
    setStressMult,
    supplierDelay,
    setSupplierDelay,
    loadCore,
    loadEvaluation,
  };
}
