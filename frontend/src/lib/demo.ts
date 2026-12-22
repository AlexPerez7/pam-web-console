/** En la demo estática las pantallas abren con un tenant ficticio ya elegido,
 *  para que el visitante vea datos sin tener que seleccionarlo. */
export const DEFAULT_TENANT = import.meta.env.VITE_DEMO === "true" ? "globex" : "";
