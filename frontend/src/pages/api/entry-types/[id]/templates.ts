import { entryTypeListRoute } from "@/lib/api/entryTypeList";

/** An entry type's templates. The server checks them against the type's schema. */
export const PUT = entryTypeListRoute("templates", "templatesJson", "templates");
