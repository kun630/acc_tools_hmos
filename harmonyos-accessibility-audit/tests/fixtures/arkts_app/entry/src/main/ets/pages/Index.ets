import { router } from '@kit.ArkUI';

@Entry
@Component
struct Index {
  @State isPlaying: boolean = false;
  @State agreed: boolean = false;

  build() {
    Column() {
      // 1. icon button with stale static label + no role
      Image($r('app.media.play'))
        .width(32)
        .height(32)
        .onClick(() => {
          this.isPlaying = !this.isPlaying;
        })
        .accessibilityText('播放')

      // 2. meaningful image without label
      Image($r('app.media.banner'))
        .width('100%')
        .height(120)

      // 3. decorative image correctly hidden
      Image($r('app.media.divider'))
        .accessibilityLevel('no')

      // 4. clickable container, ungrouped children
      Row() {
        Text('消息中心')
        Text('3 条未读')
      }
      .onClick(() => {
        router.pushUrl({ url: 'pages/Message' });
      })

      // 5. bad instruction phrase in name
      Button('单指双击即可打开')
        .onClick(() => {
          this.agreed = !this.agreed;
        })

      // 6. hidden interactive button
      Button('确定')
        .accessibilityLevel('no')
        .onClick(() => {
          submit();
        })

      // 7. Text clickable without Button role
      Text('提交')
        .onClick(() => {
          submit();
        })

      // 8. placeholder-only input
      TextInput({ placeholder: '手机号' })
        .width('100%')

      // 9. empty group
      Row() {
        Blank()
      }
      .accessibilityGroup(true)

      // 10. good group
      Row() {
        Text('08:30')
        Text('北京')
      }
      .accessibilityGroup(true)
      .accessibilityText('时间 08:30，北京')

      // 11. small target
      Button('添加')
        .width(24)
        .height(24)
        .onClick(() => {
          add();
        })

      // 12. low contrast
      Text('低对比度文本')
        .fontColor('#777777')
        .backgroundColor('#888888')

      // 13. small font
      Text('小字说明')
        .fontSize(10)

      // 14. custom toggle checkbox
      Image($r('app.media.ic_check'))
        .width(40)
        .height(40)
        .onClick(() => {
          this.agreed = !this.agreed;
        })

      // 15. group with interactive child
      Row() {
        Text('通知')
        Toggle({ type: ToggleType.Switch, isOn: true })
          .onChange((isOn: boolean) => {
            this.agreed = isOn;
          })
      }
      .accessibilityGroup(true)
      .accessibilityText('通知开关')

      // 16. button with resource text and dim opacity disabled style
      Button($r('app.string.submit'))
        .opacity(0.4)
        .onClick(() => {
          submit();
        })
    }
    .width('100%')
    .height('100%')
    .backgroundColor('#FFFFFF')
  }

  submit() {}
  add() {}
}
