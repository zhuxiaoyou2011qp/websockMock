# 目标
1.参考example/cleanfloor/client/sender 使用python实现一个websocket mock 客户端

# 需求点如下
1.客户端可以新建一个工作区，工作区对应一个文件夹

2.文件夹有三个子项，sender, replay, timer分别对应请求，回复，定时器。

3.每个文件夹对应有多个json，支持发送多个，接受多个

4.软件有UI，分为菜单栏，上部分和下部分；
4.1 菜单栏可以新建工作区，打开一个新的文件夹作为工作目录，还可以设置websocket目标ip和端口；
4.2 上部分是一个tab页面，可以切换页面，sender,replay,timer三个tab页面；页面有一个+号按钮，可以创建一个测试项即关联工作区一个json，点击+弹出子页面，输入type和data，后把用户填入内容填入json中
4.3 软件下部分像postman一样，展示websocket连接状态和通讯报文
