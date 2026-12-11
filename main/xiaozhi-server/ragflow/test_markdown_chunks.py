import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from markdown_chunks import install, paragraphs, qa_pairs


class MarkdownChunksTest(unittest.TestCase):
    def test_paragraphs_keep_structural_boundaries_and_heading_context(self):
        source = (
            "\ufeff# A1\r\n\r\n## 安装\r\n\r\n"
            "连接电源。\r\n等待指示灯点亮。\r\n\r\n"
            "1. 打开设置\r\n   - 选择设备\r\n\r\n"
            "| 型号 | 电压 |\r\n| --- | --- |\r\n| A1 | 5 V |\r\n\r\n"
            "~~~text\r\n# 这是代码\r\n\r\nA: 也是代码\r\n~~~\r\n\r\n"
            "## 售后\r\n\r\n保修期一年。"
        )
        chunks = list(paragraphs(source))
        self.assertEqual(len(chunks), 5)
        self.assertEqual(chunks[0], "# A1\n## 安装\n\n连接电源。\n等待指示灯点亮。")
        self.assertTrue(chunks[1].endswith("1. 打开设置\n   - 选择设备"))
        self.assertTrue(chunks[2].endswith("| A1 | 5 V |"))
        self.assertTrue(chunks[3].endswith("~~~text\n# 这是代码\n\nA: 也是代码\n~~~"))
        self.assertEqual(chunks[4], "# A1\n## 售后\n\n保修期一年。")

    def test_qa_keeps_full_answers_and_ignores_code_markers(self):
        source = """# A1 FAQ

## 配网

### A1 怎么连接 Wi-Fi？

先打开应用。

#### 配网步骤

- 选择 A1
- 输入密码

~~~text
Q: 这行在代码里

### 这行也在代码里？
~~~

### **如何切换网络？**

到设置页重新配网。

## 日常使用

**Q:** Does A1 work offline?
**A:** It does.

本地定时还能工作。

问：支持什么电源？
答：五伏。
"""
        pairs = list(qa_pairs(source))
        self.assertEqual([q for q, _ in pairs], [
            "A1 怎么连接 Wi-Fi？", "如何切换网络？", "Does A1 work offline?", "支持什么电源？",
        ])
        self.assertIn("#### 配网步骤\n\n- 选择 A1\n- 输入密码", pairs[0][1])
        self.assertIn("Q: 这行在代码里\n\n### 这行也在代码里？", pairs[0][1])
        self.assertEqual(pairs[1][1], "到设置页重新配网。")
        self.assertEqual(pairs[2][1], "It does.\n\n本地定时还能工作。")
        self.assertEqual(pairs[3][1], "五伏。")

    def test_preserves_heading_faq_with_no_question_punctuation(self):
        source = "# FAQ\n\n## 离线播放\n\n本地文件可以播放。\n\n## 电源\n\n使用五伏电源。"
        self.assertEqual(list(qa_pairs(source)), [
            ("离线播放", "本地文件可以播放。"), ("电源", "使用五伏电源。"),
        ])

    def test_reports_unanswered_question(self):
        with self.assertRaisesRegex(ValueError, "A1 如何配网"):
            list(qa_pairs("## A1 如何配网？\n\n## 怎么重置？\n\n按住重置键。"))

    def test_worker_dispatches_only_markdown_paragraphs_and_qa(self):
        native_naive = Mock(return_value=["native naive"])
        native_qa = Mock(return_value=["native qa"])
        qa_format = Mock(return_value={"content_with_weight": "question and answer"})
        factory = {
            "naive": SimpleNamespace(chunk=native_naive),
            "qa": SimpleNamespace(chunk=native_qa, beAdoc=qa_format),
        }
        modules = {
            "deepdoc.parser.utils": SimpleNamespace(get_text=lambda name, data: data.decode()),
            "rag.nlp": SimpleNamespace(
                rag_tokenizer=SimpleNamespace(tokenize=lambda value: value),
                tokenize=lambda item, content, english: item.update(content_with_weight=content),
            ),
        }
        with patch.dict("sys.modules", modules):
            install(factory)

        paragraph = factory["naive"].chunk("A1.MD", b"# A1\n\nOne block.", parser_config={"delimiter": "\n"})
        self.assertEqual(paragraph[0]["content_with_weight"], "# A1\n\nOne block.")
        self.assertEqual(factory["naive"].chunk("A1.md", b"Text", parser_config={"delimiter": "\n!?"}), ["native naive"])
        self.assertEqual(factory["qa"].chunk("A1.docx", b"Text"), ["native qa"])
        self.assertEqual(factory["qa"].chunk("A1.markdown", b"Q: Reset?\nA: Hold the button."), [
            {"content_with_weight": "question and answer"},
        ])
        self.assertEqual(qa_format.call_args.args[1:3], ("Reset?", "Hold the button."))


if __name__ == "__main__":
    unittest.main()
