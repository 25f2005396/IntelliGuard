import { z } from "zod";

/** Matches the backend limits; the backend also rejects passwords containing the username. */
export const newPassword = z
  .string()
  .min(12, "Use at least 12 characters")
  .max(128, "Use at most 128 characters");
