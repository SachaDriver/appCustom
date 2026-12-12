class Videos{
    constructor(){
        this.videos = []
        this.idx = 0
        this.data = []
        this.step = 2
        this.chars = '@%#*+=-:. '
        this.threshold = ~~(255 * ((this.chars.length - 1) / this.chars.length))
        this.currentVideo = null

        this.init()
    }


    // init
    async init(){
        this.initCanvas()
    }


    // canvas
    initCanvas(){
        this.createCanvas()
    }
    createCanvas(){
        this.canvas = document.createElement('canvas')
        this.ctx = this.canvas.getContext('2d', {willReadFrequently: true})
    }
    setCanvasSize(video){
        this.canvas.width = video.videoWidth
        this.canvas.height = video.videoHeight
    }


    // video
    initVideo(){
    }
    async setVideos(){
        this.videos = await this.loadVideos()
    }
    playVideo(name){
        this.videos.forEach(video => {
            const {filename} = video

            if(filename === name){
                this.currentVideo = video
                video.play().catch(error => console.error('Lecture de ' + name, error))
                this.setCanvasSize(video)
            }else{
                video.pause()
                video.currentTime = 0
            }
        })
    }


    // load
    loadVideo({filename, src}){
        return new Promise((resolve, reject) => {
            const video = document.createElement('video')
            video.preload = "auto"
            video.playsInline = true
            video.muted = true
            video.loop = true
            video.filename = filename

            video.onloadedmetadata = () => {
                resolve(video)
            }
            video.onerror = () => {
                if (video.src.startsWith('data:')) {
                    reject(new Error('Vidéo indisponible : ' + filename))
                } else {
                    video.src = MIME + base64[filename]
                }
            }
            video.src = src
        })
    }
    loadVideos(){
        return Promise.allSettled(Data.map(data => this.loadVideo(data))).then(results =>
            results.flatMap(result => {
                if (result.status === 'fulfilled') return [result.value]
                console.error(result.reason)
                return []
            })
        )
    }


    // 
    getData(){
        return this.data
    }


    animate(){
        this.getVideoData()
    }
    getVideoData(){
        const video = this.currentVideo

        if (!video || video.readyState < 2) return

        const {videoWidth, videoHeight} = video

        this.ctx.drawImage(video, 0, 0, videoWidth, videoHeight)
        const {data} = this.ctx.getImageData(0, 0, videoWidth, videoHeight)

        const step = this.step
        const rows = videoHeight / step
        const cols = videoWidth / step

        const arr = []

        for(let i = 0; i < rows; i++){

            const ii = i * step
            const temp = []

            for(let j = 0; j < cols; j++){

                const jj = j * step

                let sum = 0

                for(let k = 0; k < step; k++) for(let l = 0; l < step; l++){
                    const p = data[((ii + k) * videoWidth + (jj + l)) * 4]
                    sum += p
                }

                const avg = sum / (step * step)
                const avg2 = avg > this.threshold ? 255 : avg
                const character = this.chars[~~((avg2 / 255) * (this.chars.length - 1))]

                temp.push(character)

            }

            arr.push(temp)
        }

        this.data = arr
    }
}