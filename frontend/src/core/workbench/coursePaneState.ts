export type PaneState = { visible: boolean; consumed: boolean; selectedSceneId: string | null };

export function readPane(stageId: string): PaneState {
  try {
    return (
      JSON.parse(localStorage.getItem('coursePane:' + stageId) || 'null') || {
        visible: false,
        consumed: false,
        selectedSceneId: null,
      }
    );
  } catch {
    return { visible: false, consumed: false, selectedSceneId: null };
  }
}

export function writePane(stageId: string, value: PaneState) {
  localStorage.setItem('coursePane:' + stageId, JSON.stringify(value));
}
