// Apply saved theme/accent/language before first paint to avoid a flash.
try {
  var t = localStorage.getItem("sms.theme");
  if (t === "dark" || (!t && matchMedia("(prefers-color-scheme: dark)").matches))
    document.documentElement.classList.add("dark");
  var a = localStorage.getItem("sms.accent");
  if (a) document.documentElement.dataset.accent = a;
  if (localStorage.getItem("sms.lang") === "ur") {
    document.documentElement.lang = "ur";
    document.documentElement.dir = "rtl";
  }
} catch (e) {}
