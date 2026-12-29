// Port of src/gst_states.py
export const GST_STATE_CODES = {
  "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh",
  "05": "Uttarakhand", "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh",
  "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur",
  "15": "Mizoram", "16": "Tripura", "17": "Meghalaya", "18": "Assam", "19": "West Bengal",
  "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh",
  "24": "Gujarat", "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra",
  "29": "Karnataka", "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu",
  "34": "Puducherry", "35": "Andaman and Nicobar Islands", "36": "Telangana",
  "37": "Andhra Pradesh", "38": "Ladakh", "97": "Other Territory",
};
// JavaScript lists integer-like keys ("10".."97") before "01".."09", so restore the numeric order.
const OFFICIAL = Object.keys(GST_STATE_CODES).sort().map((k) => GST_STATE_CODES[k]);
const ALIASES = { orissa: "odisha", pondicherry: "puducherry", nctofdelhi: "delhi",
  jammukashmir: "jammuandkashmir", andamanandnicobar: "andamanandnicobarislands" };

const norm = (name) => {
  const n = name.toLowerCase().replaceAll("&", "and").replace(/[^a-z]/g, "");
  return Object.hasOwn(ALIASES, n) ? ALIASES[n] : n;
};
export const stateNameForCode = (code) => GST_STATE_CODES[String(code).trim().padStart(2, "0")] ?? null;
export const statesEqual = (a, b) => Boolean(a && b) && norm(a) === norm(b);
export const displayState = (name) =>
  OFFICIAL.find((o) => statesEqual(o, name)) ??
  name.trim().replace(/\p{L}+/gu, (w) => w[0].toUpperCase() + w.slice(1).toLowerCase());
