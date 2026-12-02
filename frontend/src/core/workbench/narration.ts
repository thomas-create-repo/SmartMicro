import { useEffect, useRef, useState } from 'react';
import type { Scene, Stage } from '@/core/contracts';
import type { Session } from '@/core/types';
import { api, ApiError } from '@/core/api';
import { audioController } from '@/core/audio';

export type Draft = { text: string; baseText: string; expectedRevision: number; requestId: string; error?: string };
export type NarrationJob = {
  id: string;
  stageId: string;
  sceneId: string;
  status: string;
  segments: { actionId: string; status: string; error?: { message: string } }[];
};

type Options = {
  stage?: Stage;
  session?: Session;
  scene?: Scene;
  hasDrafts: boolean;
  setBusy: (busy: boolean) => void;
  onSaved: (stage: Stage) => void;
  onRefresh: () => Promise<Stage>;
  onError: (message: string) => void;
};

export function useNarration({ stage, session, scene, hasDrafts, setBusy, onSaved, onRefresh, onError }: Options) {
  const [job, setJob] = useState<NarrationJob>();
  const polling = useRef(0);
  function jobKey() {
    return `narrationJob:${stage?.id}:${scene?.id}`;
  }
  const storedJob = stage && scene ? localStorage.getItem(jobKey()) : null;
  useEffect(() => {
    const token = ++polling.current;
    setJob(undefined);
    if (!stage || !scene) return;
    const id = (session?.operation?.kind === 'narration' ? session.operation.id : null) || storedJob;
    if (!id) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function poll() {
      try {
        const value = await api<NarrationJob>(`/api/narration-jobs/${id}`);
        if (token !== polling.current) return;
        if (value.stageId === stage?.id && value.sceneId === scene?.id) setJob(value);
        if (value.status === 'running') timer = setTimeout(() => void poll(), 1000);
        else await onRefresh();
      } catch (error) {
        if (token === polling.current) {
          onError(String(error));
          timer = setTimeout(() => void poll(), 3000);
        }
      }
    }
    void poll();
    return () => {
      polling.current++;
      clearTimeout(timer);
    };
  }, [stage?.id, scene?.id, session?.operation?.id, storedJob]);
  async function setVoice(voice: string) {
    if (!stage || !session) return;
    setBusy(true);
    audioController.stop();
    const key = 'teacherVoiceRequest:' + stage.id;
    let request = { sessionId: session.id, expectedRevision: stage.revision, requestId: crypto.randomUUID(), voice };
    try {
      const prior = JSON.parse(localStorage.getItem(key) || 'null');
      if (prior && prior.sessionId === request.sessionId && prior.voice === voice) request = prior;
    } catch {}
    localStorage.setItem(key, JSON.stringify(request));
    try {
      const saved = await api<Stage>(`/api/courses/${stage.id}/teacher-voice`, {
        method: 'PATCH',
        body: JSON.stringify(request),
      });
      localStorage.removeItem(key);
      onSaved(saved);
    } catch (error) {
      if (error instanceof ApiError && error.status >= 400 && error.status < 500) localStorage.removeItem(key);
      throw error;
    } finally {
      setBusy(false);
    }
  }
  async function tts(actionIds?: string[], force = false) {
    if (!stage || !scene || !session || hasDrafts) return;
    setBusy(true);
    audioController.stop();
    const storageKey = 'narrationRequest:' + stage.id + ':' + scene.id;
    const body = {
      sessionId: session.id,
      expectedRevision: stage.revision,
      requestId: crypto.randomUUID(),
      actionIds,
      force,
    };
    let request = body;
    try {
      const prior = JSON.parse(localStorage.getItem(storageKey) || 'null');
      if (
        prior &&
        prior.sessionId === body.sessionId &&
        !!prior.force === force &&
        JSON.stringify(prior.actionIds) === JSON.stringify(body.actionIds)
      )
        request = prior;
    } catch {}
    localStorage.setItem(storageKey, JSON.stringify(request));
    try {
      const value = await api<NarrationJob>(`/api/courses/${stage.id}/scenes/${scene.id}/tts`, {
        method: 'POST',
        body: JSON.stringify(request),
      });
      localStorage.setItem(jobKey(), value.id);
      localStorage.removeItem(storageKey);
      setJob(value);
      onSaved(await onRefresh());
    } catch (error) {
      if (error instanceof ApiError && error.status >= 400 && error.status < 500) localStorage.removeItem(storageKey);
      onError(String(error));
    } finally {
      setBusy(false);
    }
  }
  return { job, setVoice, tts };
}
