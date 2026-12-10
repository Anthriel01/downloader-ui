import { createContext, useContext } from "react";

export type CutSource =
  | { kind: "item"; jobId: string; itemId: string; src: string; title: string; duration: number | null; media: "video" | "audio" }
  | { kind: "url"; url: string };

/** Opens the trimmer. Provided once by App, used wherever something can be cut. */
export const CutterContext = createContext<(source: CutSource) => void>(() => {});
export const useCutter = () => useContext(CutterContext);
export const CLIP_EXTENSION = "video-cut";
