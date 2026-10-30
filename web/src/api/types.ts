// The API's types, generated from the backend's Pydantic models into schema.gen.ts
// (`make api-types`). This file only adds the names the app uses and the few types that exist
// only on the client; do not redeclare API shapes here.

export type * from "./schema.gen";
import type { UserOut } from "./schema.gen";

/** A signed-in user or a row on the Users page. */
export type User = UserOut;

/** The search page's filter; the API takes the same values in `?type=`. */
export type SearchType = "all" | "course" | "program";
