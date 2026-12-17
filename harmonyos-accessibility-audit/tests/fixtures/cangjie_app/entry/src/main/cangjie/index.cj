package ohos_app_cangjie_entry

import kit.UIKit.*
import ohos.state_macro_manage.*

@Entry
@Component
class EntryView {
    @State var isPlaying: Bool = false
    @State var agreed: Bool = false

    @Builder
    func CardTitle() {
        Row {
            Text("卡片标题")
            Text("卡片副标题")
        }.accessibilityGroup(true)
    }

    func build() {
        Column {
            Image(@r(app.media.play)).width(32).height(32).onClick {
                evt => this.isPlaying = !this.isPlaying
            }.accessibilityText("播放")

            Image(@r(app.media.banner))
                .width(100.percent)
                .height(120)

            Image(@r(app.media.divider)).accessibilityLevel("no")

            Row {
                Text("消息中心")
                Text("3 条未读")
            }.onClick {
                evt => openMessages()
            }

            Button("单指双击即可打开").onClick {
                evt => this.agreed = !this.agreed
            }

            Button("确定").accessibilityLevel("no").onClick {
                evt => submit()
            }

            Text("提交").onClick {
                evt => submit()
            }

            TextInput(placeholder: "手机号").width(100.percent)

            Row {
                Text("08:30")
                Text("北京")
            }.accessibilityGroup(true).accessibilityText("时间 08:30，北京")

            Button("添加").width(24).height(24).onClick {
                evt => add()
            }

            Text("低对比度文本").fontColor(Color.GRAY).backgroundColor(Color.BLACK).fontSize(10)

            this.CardTitle()

            Row {
                Text("通知")
                Toggle(isOn: true).onChange {
                    isOn => this.agreed = isOn
                }
            }.accessibilityGroup(true).accessibilityText("通知开关")
        }.width(100.percent).height(100.percent).backgroundColor(Color.WHITE)
    }
}
