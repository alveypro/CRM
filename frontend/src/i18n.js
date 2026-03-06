import { ref } from "vue";

const STORAGE_KEY = "xinnai-lang";

const messages = {
  "zh-CN": {
    title: "售后工单中枢",
    subtitle: "低成本启动，覆盖报修、保修判定、维修、配件申请与关闭确认。",
    export: "导出工单CSV",
    language: "语言",
  },
  "en-US": {
    title: "After-Sales Work Orders",
    subtitle:
      "Low-cost start, covering repair requests, warranty, repair, parts, and closure.",
    export: "Export Work Orders CSV",
    language: "Language",
  },
};

const lang = ref(localStorage.getItem(STORAGE_KEY) || "zh-CN");

function setLang(value) {
  lang.value = value;
  localStorage.setItem(STORAGE_KEY, value);
}

function t(key) {
  return messages[lang.value]?.[key] || messages["zh-CN"][key] || key;
}

export { lang, setLang, t };
