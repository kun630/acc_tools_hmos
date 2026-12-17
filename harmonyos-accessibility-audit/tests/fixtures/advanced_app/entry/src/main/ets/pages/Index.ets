import { router } from '@kit.ArkUI';

@Entry
@Component
struct Index {
  @State agreed: boolean = false;
  private canvasContext: CanvasRenderingContext2D = new CanvasRenderingContext2D();

  build() {
    Column() {
      // 1. label-in-name mismatch: visible 提交 vs spoken 发送
      Button('提交')
        .accessibilityText('发送')
        .onClick(() => { this.submit(); })

      // 2. redundant description equals name -> safe removal
      Button('保存')
        .accessibilityText('保存')
        .accessibilityDescription('保存')
        .onClick(() => { this.save(); })

      // 3. nested interactive controls: clickable Row containing Button
      Row() {
        Text('订单卡片')
        Button('查看详情')
          .onClick(() => { router.pushUrl({ url: 'pages/Settings' }); })
      }
      .onClick(() => { this.openOrder(); })

      // 4. custom drawing without virtual node / name
      Canvas(this.canvasContext)
        .width(200)
        .height(100)
        .onClick(() => { this.draw(); })

      // 5. progress indicator without accessible state text
      LoadingProgress()
        .width(40)
        .height(40)

      // 6. fixed height too small for font size (large-font clipping risk)
      Text('提示信息')
        .height(20)
        .fontSize(16)

      // 7. navigation button with stable id (runtime mapping + page graph)
      Button('下一步')
        .id('next_btn')
        .onClick(() => { router.pushUrl({ url: 'pages/Settings' }); })

      // 8. inline suppression: decorative image waived in source
      // a11y-ignore-next-line A11Y-NAME-002: 装饰性背景图已人工确认
      Image($r('app.media.bg'))
        .width(20)
        .height(20)

      // 9. disabled FONT-001 candidate (would be flagged but rule disabled in test config)
      Text('小字')
        .fontSize(10)
        .width(100)
        .height(40)
    }
    .width('100%')
    .height('100%')
  }

  submit() {}
  save() {}
  openOrder() {}
  draw() {}
}
