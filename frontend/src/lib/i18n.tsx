import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";

export type Lang = "en" | "ur";

const ur: Record<string, string> = {
  Dashboard: "ڈیش بورڈ",
  Students: "طلباء",
  "New admission": "نیا داخلہ",
  Classes: "کلاسیں",
  Attendance: "حاضری",
  "Staff attendance": "عملے کی حاضری",
  Fees: "فیس",
  "Collect fee": "فیس وصولی",
  Vouchers: "واؤچرز",
  Defaulters: "نادہندگان",
  Staff: "عملہ",
  Calendar: "کیلنڈر",
  Users: "صارفین",
  "Audit log": "آڈٹ لاگ",
  Settings: "ترتیبات",
  "Sign out": "سائن آؤٹ",
  Search: "تلاش",
  "Search students, staff, vouchers…": "طلباء، عملہ، واؤچر تلاش کریں…",
  "Total students": "کل طلباء",
  Teachers: "اساتذہ",
  "Support staff": "معاون عملہ",
  "Classes / sections": "کلاسیں / سیکشن",
  "Today's attendance": "آج کی حاضری",
  Present: "حاضر",
  Absent: "غیر حاضر",
  Leave: "رخصت",
  Late: "تاخیر",
  "Half day": "آدھا دن",
  Holiday: "تعطیل",
  "Monthly collection": "ماہانہ وصولی",
  "Pending fees": "واجب الادا فیس",
  "Net balance": "خالص بیلنس",
  "Upcoming events": "آنے والے پروگرام",
  Birthdays: "سالگرہ",
  "Recent activity": "حالیہ سرگرمی",
  "New admissions": "نئے داخلے",
  "Class-wise students": "کلاس وار طلباء",
  "Fee collection (12 months)": "فیس وصولی (۱۲ ماہ)",
  Save: "محفوظ کریں",
  Cancel: "منسوخ",
  Name: "نام",
  "Father name": "والد کا نام",
  Class: "کلاس",
  Section: "سیکشن",
  Roll: "رول نمبر",
  Status: "حیثیت",
  Actions: "اقدامات",
  "Sign in": "سائن ان",
  Username: "صارف نام",
  Password: "پاس ورڈ",
  "Mark all present": "سب کو حاضر لگائیں",
  "Save attendance": "حاضری محفوظ کریں",
  "Print register": "رجسٹر پرنٹ کریں",
  Amount: "رقم",
  Balance: "بقایا",
  Receipt: "رسید",
  Notifications: "اطلاعات",
  "No notifications": "کوئی اطلاع نہیں",
};

type Ctx = { lang: Lang; setLang: (l: Lang) => void; t: (s: string) => string; dir: "ltr" | "rtl" };
const I18nContext = createContext<Ctx | null>(null);

export function I18nProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(() =>
    localStorage.getItem("sms.lang") === "ur" ? "ur" : "en",
  );
  useEffect(() => {
    document.documentElement.lang = lang;
    document.documentElement.dir = lang === "ur" ? "rtl" : "ltr";
  }, [lang]);
  const setLang = useCallback((l: Lang) => {
    localStorage.setItem("sms.lang", l);
    setLangState(l);
  }, []);
  const t = useCallback((s: string) => (lang === "ur" ? (ur[s] ?? s) : s), [lang]);
  return (
    <I18nContext.Provider value={{ lang, setLang, t, dir: lang === "ur" ? "rtl" : "ltr" }}>
      {children}
    </I18nContext.Provider>
  );
}

export function useI18n() {
  const c = useContext(I18nContext);
  if (!c) throw new Error("I18nProvider missing");
  return c;
}
