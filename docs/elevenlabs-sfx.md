# ElevenLabs 持续播放与停止

本提交在原有短音效播放上增加持续播放，不修改Broker配置，不包含AudioLib接入。

- playback=continuous时循环本次下载的音频，不说时长则持续到用户叫停、打断或断线。
- play_duration_minutes用于定时，seconds仍为单段生成长度；只生成一次。
- operation=stop走现有打断流程，清空待播放队列；同轮打断代次变化也会取消旧任务。
- 引导语→音效→讲解适用于单次音效；持续播放不追加讲解，引导语跟随对话语言。
- FFmpeg使用单进程循环解码，按重采样后的样本数定时，音频队列受限，循环音频不累计成整段上报副本。
- 本步骤使用临时文件，持久声音库与最近媒体上下文由后续独立提交加入。

验证：check_sfx_playback.py、check_sfx_sleep.py、check_sfx_sequence.py覆盖短音效回归、定时帧数、MP3循环时长、无期限循环取消和双流式TTS顺序。测试使用本地音频和模拟生成接口，不调用付费模型。
部署：沿用既有ElevenLabs MCP配置，更新探索版并重启；无需新增环境变量或修改broker.env。回退时先停止长播，再恢复前一版本。
