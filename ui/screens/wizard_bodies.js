/** Thân từng bước của wizard: ① ② ③a ③b ④ ⑤. */
import { render as step1 } from "./step1.js";
import { render as step2 } from "./step2.js";
import { render as step3a } from "./step3a.js";
import { render as step3b } from "./step3b.js";
import { render as step4 } from "./step4.js";
import { render as step5 } from "./step5.js";

export const bodies = { "1": step1, "2": step2, "3a": step3a, "3b": step3b, "4": step4, "5": step5 };
