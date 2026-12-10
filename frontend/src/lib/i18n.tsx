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
  "Parent portal": "والدین کا پورٹل",
  "Change password": "پاس ورڈ تبدیل کریں",
  "Your password was given to you by the school. Please choose your own password now.": "آپ کا پاس ورڈ اسکول نے دیا تھا۔ براہ کرم اب اپنا پاس ورڈ منتخب کریں۔",
  "Could not load": "لوڈ نہیں ہو سکا",
  "Assalam-o-Alaikum": "السلام علیکم",
  "No children linked yet": "ابھی کوئی بچہ منسلک نہیں",
  "Ask the school office to link your children to your account.": "اپنے بچوں کو اکاؤنٹ سے منسلک کرنے کے لیے اسکول آفس سے رابطہ کریں۔",
  "Not placed in a class": "کسی کلاس میں نہیں",
  "Today": "آج",
  "Not marked": "درج نہیں",
  "This month": "اس ماہ",
  "Fee due": "واجب فیس",
  "Paid": "ادا شدہ",
  "Upcoming at school": "اسکول میں آنے والے پروگرام",
  "Nothing scheduled in the next weeks.": "اگلے چند ہفتوں میں کچھ طے نہیں۔",
  "tentative": "متوقع",
  "School office": "اسکول آفس",
  "Not found": "نہیں ملا",
  "Home": "ہوم",
  "All children": "تمام بچے",
  "Results": "نتائج",
  "Homework": "ہوم ورک",
  "Timetable": "ٹائم ٹیبل",
  "Transport & library": "ٹرانسپورٹ اور لائبریری",
  "This session": "یہ تعلیمی سال",
  "days marked": "دن درج",
  "No days marked yet": "ابھی کوئی دن درج نہیں",
  "Total due": "کل واجب الادا",
  "Due by": "آخری تاریخ",
  "All fees are paid. Thank you!": "تمام فیس ادا ہو چکی ہے۔ شکریہ!",
  "No vouchers yet.": "ابھی کوئی واؤچر نہیں۔",
  "Due": "آخری تاریخ",
  "Overdue": "تاخیر شدہ",
  "Partly paid": "جزوی ادا",
  "Unpaid": "غیر ادا شدہ",
  "Total": "کل",
  "Voucher": "واؤچر",
  "Payments": "ادائیگیاں",
  "No results yet": "ابھی کوئی نتیجہ نہیں",
  "Results appear here once the school publishes them.": "اسکول کی طرف سے جاری ہونے کے بعد نتائج یہاں نظر آئیں گے۔",
  "Pass": "پاس",
  "Fail": "فیل",
  "Marks": "نمبر",
  "Position in section": "سیکشن میں پوزیشن",
  "in class": "کلاس میں",
  "Report card": "رزلٹ کارڈ",
  "No homework in the last two weeks": "پچھلے دو ہفتوں میں کوئی ہوم ورک نہیں",
  "Show older": "پرانے دکھائیں",
  "No timetable published yet": "ابھی ٹائم ٹیبل جاری نہیں ہوا",
  "Mon": "پیر",
  "Tue": "منگل",
  "Wed": "بدھ",
  "Thu": "جمعرات",
  "Fri": "جمعہ",
  "Sat": "ہفتہ",
  "School transport": "اسکول ٹرانسپورٹ",
  "Not using school transport.": "اسکول ٹرانسپورٹ استعمال نہیں کرتے۔",
  "Route": "روٹ",
  "Stop": "اسٹاپ",
  "Pick-up": "لینے کا وقت",
  "Drop-off": "چھوڑنے کا وقت",
  "No": "نہیں",
  "Vehicle": "گاڑی",
  "Monthly fee": "ماہانہ فیس",
  "Driver": "ڈرائیور",
  "Library books": "لائبریری کتب",
  "No library books borrowed.": "لائبریری سے کوئی کتاب نہیں لی گئی۔",
  "Return by": "واپسی",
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
