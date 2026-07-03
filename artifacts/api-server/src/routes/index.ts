import { Router, type IRouter } from "express";
import healthRouter from "./health";
import watchlistRouter from "./watchlist";
import reportsRouter from "./reports";

const router: IRouter = Router();

router.use(healthRouter);
router.use(watchlistRouter);
router.use(reportsRouter);

export default router;
