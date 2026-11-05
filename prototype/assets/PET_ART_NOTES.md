# 秧秧桌宠形象设计

使用内置图像生成工具完成。输入为用户提供的两张角色参考图；没有使用 API 或命令行图像生成路径。

## 造型依据

第一张 Q 版提供圆润头部、短小身体、柔和表情和袖口轮廓。第二张立绘提供角色辨识细节：深蓝长发、翘起的发梢、蓝白羽毛状发尾、金色燕形发饰、金环、红流苏、青蓝飘带，以及蓝黑白服饰配色。

桌宠采用完整站立造型，默认不携带大鼓、长剑或鸟类伙伴，避免遮挡身体。基础版为约两头身的二维动漫风格，动作版保持相同构图、脚底位置和服饰。四张图均为 1254 × 1254 RGBA PNG，具有真实透明通道，运行时缩小展示。

## 文件

| 状态 | 项目内文件 | 行为 |
| --- | --- | --- |
| 站立 | `yangyang_idle.png` | 常驻待机与轻微起伏 |
| 眨眼 | `yangyang_blink.png` | 约每 3 至 6 秒短暂切换 |
| 招手 | `yangyang_wave.png` | 点击或互动时展示 |
| 打盹 | `yangyang_sleep.png` | 90 秒无操作后展示 |

这些是四个姿态帧，尚非连续骨骼动画。人物图案与表情已经检查；实际桌面浮窗尚未完成截图级视觉验收。

## 基础图生成提示词

Use case: stylized-concept. Asset type: transparent desktop virtual pet character sprite, full body, single character. Create a polished super-deformed chibi Yangyang from Wuthering Waves based on BOTH supplied references. Image 1 is the PRIMARY proportion and cuteness reference: huge rounded head, very tiny plump body, about 2.1 heads tall, small mitten hands and little feet, charming premium game mascot, NOT a teenager with a smaller body. Image 2 is the identity, color, hairstyle and costume reference: dark ink navy hair with one distinctive ahoge, rounded layered bangs with a small center opening, long thick side locks and flowing hair ending in ice-blue and white feathered tips; tiny gold swallow-shaped hairpins, dark feather hair ornament with a gold ring and RED tassel on the character's right (viewer left), pale cyan ribbon. Preserve gentle teal-blue eyes, subtle blue forehead accent, soft rosy cheeks. Outfit adapted faithfully into modest chibi shapes: blue-black and ice-blue Chinese fantasy dress with light white feather layers at the skirt and sleeves, white collar/scarf elements, dark sleeves with elegant restrained silver patterns, cobalt details, dark little boots. More cute and rounded than the standing poster, consistent with the first ref. Render clean 2D anime cel illustration with soft painted highlights and dark navy clean outlines, NOT 3D. Default idle pose: front-facing with a very slight 3/4 turn, both feet visible standing together, one little hand resting near chest, other relaxed, gentle closed-mouth smile, eyes open. Hair, ribbons and feather ends have an appealing compact silhouette that reads clearly when downscaled to 180 px high. Canvas square approximately 1024x1024, character fills 85 percent height, fully visible including ahoge, hair ends and boots, centered. Actual transparent alpha background with no environment, no ground, no shadow, no background color or checkerboard. Exactly one character, no drum, no sword, no bird companion, no text, no logos, no watermark, no caption, no border.

## 眨眼图编辑提示词

Edit target: the supplied transparent full-body chibi Yangyang sprite. Identity-preserve, precise-object-edit. Change ONLY her two eyes to softly closed happy eyelid arcs, a natural 150ms blink animation frame. Every other pixel arrangement should match as closely as possible: exact same face, head size, hair silhouette, ahoge, gold swallow pins, red tassel, white-blue feathers, outfit, hand position, legs, expression of mouth, colors, shading, framing, and canvas size. Keep full body in the EXACT SAME standing position and scale, centered and baseline aligned. No head tilt, no new pose. Preserve genuine transparent alpha background. No text, no logos, no checkerboard, no ground shadow. This is an animation frame of the SAME sprite, not a redesign.

## 招手图编辑提示词

Edit target: the supplied transparent full-body chibi Yangyang sprite. Identity-preserve, precise-object-edit. Change ONLY the viewer-right arm/hand currently held near her chest: raise that small mitten hand beside her cheek into a gentle friendly greeting, tiny open palm. Keep the head and face in precisely the same position and scale, keep eyes open with same gentle smile. Preserve the rest of the body and silhouette: exact dark navy hair, blue-white feather tips, gold swallow hairpins, red tassel, blue ribbons, modest Chinese fantasy costume and short boots. Same rendering, same 1254x1254 square canvas, exact same camera, character centered same foot baseline. Authentic chubby 2.1-head chibi proportions. A single animation pose sprite, not a design sheet. Actual transparent alpha background. No text, no symbols, no logo, no shadow or stage.

## 打盹图编辑提示词

Edit target: the supplied transparent full-body chibi Yangyang sprite. Identity-preserve. Create the idle drowsy animation frame by changing ONLY her eyes to relaxed closed downward arcs and softening the mouth to a tiny peaceful smile. Keep standing idle pose, both hands and arms in their existing exact positions, head upright in exact same position and scale, no pillow, no furniture, no sitting, no lying down, no Z letters or particles. Preserve every recognizable detail of this same character: dark navy hair, ahoge, gold swallow pins, red tassel, blue-white feather tips, same outfit, same boots. Same clean high quality anime cel illustration. Exact same square canvas, centered scale and baseline as supplied. Transparent alpha background, no text, no logo, no shadow. Animation frame, not a redesign.

本素材用于非官方项目的概念验证，不是官方发布的角色美术。
