@Entry
@Component
struct Settings {
  build() {
    Column() {
      Text('设置页')
        .fontSize(16)
        .width('100%')
        .height(40)
      Button('返回')
        .onClick(() => { this.goBack(); })
        .width(120)
        .height(48)
    }
    .width('100%')
    .height('100%')
  }

  goBack() {}
}
