// The portal's Content-Security-Policy forbids code made from text, which zod would try first.
// Import this before anything that makes a schema.
import { z } from "zod";

z.config({ jitless: true });
