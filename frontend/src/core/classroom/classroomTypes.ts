export type ExitPrompt = {
  label: string;
  dialogueId: string | null;
  generation: number;
  resolve: (answer: boolean) => void;
};
