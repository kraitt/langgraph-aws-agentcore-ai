import { createContext, useContext } from "react";
import type { Handler } from "./api";

/** The handler signed in, which App provides to every page. */
export const Me = createContext<Handler | null>(null);

export const useMe = () => useContext(Me);
