@Entry
@Component
struct Orphan {
  build() {
    Column() {
      Text('孤立页面（未被任何跳转指向）')
        .fontSize(16)
        .width('100%')
        .height(40)
    }
    .width('100%')
    .height('100%')
  }
}
